// Included in parallel_task.c. Only the owning loop touches the descriptor
// tables, timers, and watches. Compute workers publish under the pool lock.
#ifdef XTS_TASK_TCP
#include "async_tcp.h"
#endif

#ifdef XTS_TASK_FILES
static xts_task_outcome parallel_file_step(xts_task_frame *frame) {
  xts_async_file_request *req = (xts_async_file_request *)frame;
  req->code = stream_transfer(req->stream, req->data, req->length, &req->count);
  return (xts_task_outcome){.action = XTS_TASK_DONE};
}

static void parallel_file_finished(xts_task_frame *frame, bool ok) {
  xts_async_file_request *req = (xts_async_file_request *)frame;
  xts_parallel_scope *scope = req->scope;
  if (!ok) req->code = 7;
  // The loop may immediately reuse or free the request after publication.
  atomic_store_explicit(&req->done, true, memory_order_release);
  parallel_signal(scope);
}

XTS_PARALLEL_INTERNAL void xts_async_file_start(xts_async_loop *loop, xts_async_file_request *req,
    xts_async_job *continuation, size_t handle, void *data, size_t capacity, bool writing, size_t length) {
  xts_parallel_scope *scope = loop->parallel;
  req->count = 0;
  req->code = stream_acquire(handle, writing, capacity, length, &req->stream);
  if (req->code) {
    if (!xts_async_post(loop, continuation)) loop->failure = "could not resume file transfer";
    return;
  }
  // Blocking filesystem calls have their own bounded lane. Never block a
  // compute worker or start one thread per transfer.
  if (!scope->files) scope->files = xts_task_pool_open(1);
  req->scope = scope;
  req->continuation = continuation;
  req->data = data;
  req->length = length;
  req->frame.resume = parallel_file_step;
  atomic_init(&req->frame.claimed, false);
  atomic_init(&req->done, false);
  if (!scope->files || !parallel_arm(loop, scope) ||
      !xts_task_pool_submit(scope->files, &req->frame, parallel_file_finished)) {
    req->stream->busy = false;
    loop->failure = "could not queue file transfer";
    return;
  }
  req->next = scope->transfers;
  scope->transfers = req;
}

static void parallel_drain_files(xts_async_loop *loop, xts_parallel_scope *scope) {
  xts_async_file_request **link = &scope->transfers;
  while (*link) {
    xts_async_file_request *req = *link;
    if (!atomic_load_explicit(&req->done, memory_order_acquire)) {
      link = &req->next;
      continue;
    }
    *link = req->next;
    req->stream->busy = false;
    if (!xts_async_post(loop, req->continuation)) loop->failure = "could not resume file transfer";
  }
}
#endif

static void parallel_io_done(xts_async_loop *loop, xts_async_job *job) {
  xts_parallel_io *io = (xts_parallel_io *)job;
  xts_parallel_scope *scope = loop->parallel;
  xts_task_scheduler *scheduler = &scope->pool->scheduler;
  pthread_mutex_lock(&scheduler->lock);
  if (scheduler->failed) {
    loop->failure = "task scheduler failed";
  } else {
    if (io->next) io->next->previous = io->previous;
    if (io->previous) io->previous->next = io->next;
    else scope->active = io->next;
    task_ready(scheduler, &io->task->frame);
    pthread_cond_signal(&scheduler->changed);
  }
  pthread_mutex_unlock(&scheduler->lock);
}

XTS_PARALLEL_INTERNAL xts_task_outcome xts_parallel_transfer(
    xts_parallel_task *task, xts_parallel_io *io, void *request, bool file,
    size_t handle, void *data, size_t capacity, bool writing, size_t option,
    bool timed, uint32_t timeout) {
  task->io = io;
  *io = (xts_parallel_io){.done = {.resume = parallel_io_done}, .task = task, .request = request,
    .file = file, .handle = handle, .data = data, .capacity = capacity, .writing = writing,
    .option = option, .timed = timed, .timeout = timeout};
  return (xts_task_outcome){.action = XTS_TASK_IO};
}

static void parallel_park_io(xts_task_frame *frame) {
  xts_parallel_task *task = (xts_parallel_task *)frame;
  xts_parallel_scope *scope = task->scope;
  if (scope->tail) scope->tail->next = task->io;
  else scope->incoming = task->io;
  scope->tail = task->io;
  parallel_signal(scope);
}

static void parallel_start_io(xts_async_loop *loop, xts_parallel_io *io) {
#ifdef XTS_TASK_FILES
  if (io->file) {
    xts_async_file_start(loop, io->request, &io->done, io->handle, io->data,
                         io->capacity, io->writing, io->option);
    return;
  }
#endif
#ifdef XTS_TASK_TCP
  if (!io->writing && io->timed) {
    xts_async_tcp_read_start(loop, io->request, &io->done, io->handle, io->data, io->capacity, io->timeout);
  } else if (io->writing && io->timed) {
    xts_async_tcp_write_timeout_start(loop, io->request, &io->done, io->handle, io->data,
                                      io->capacity, io->option, io->timeout);
  } else if (io->writing) {
    xts_async_tcp_write_start(loop, io->request, &io->done, io->handle, io->data, io->capacity, io->option);
  } else {
    xts_async_tcp_start(loop, io->request, &io->done, io->handle, io->data, io->capacity, false);
  }
#endif
}

static void parallel_process_io(xts_async_loop *loop, xts_parallel_scope *scope) {
#ifdef XTS_TASK_FILES
  parallel_drain_files(loop, scope);
#endif
  if (!scope->pool) return;
  if (atomic_load(&scope->failed)) { loop->failure = "task scheduler failed"; return; }
  xts_task_scheduler *scheduler = &scope->pool->scheduler;
  pthread_mutex_lock(&scheduler->lock);
  xts_parallel_io *io = scope->incoming;
  scope->incoming = scope->tail = NULL;
  pthread_mutex_unlock(&scheduler->lock);
  while (io) {
    xts_parallel_io *next = io->next;
    io->next = scope->active;
    if (scope->active) scope->active->previous = io;
    scope->active = io;
    if (!loop->failure) parallel_start_io(loop, io);
    io = next;
  }
}

static void parallel_close_io(xts_async_loop *loop, xts_parallel_scope *scope) {
#ifdef XTS_TASK_FILES
  // Even when the loop fails, finish any OS call before freeing its buffer.
  if (!xts_task_pool_close(scope->files) && !loop->failure) loop->failure = "file worker failed";
  for (xts_async_file_request *r = scope->transfers; r; r = r->next) r->stream->busy = false;
#endif
  if (!scope->pool || !atomic_load(&scope->running)) return;
  // Premature loop exit. Stop new publications under the same mutex that
  // parks workers, detach every watch and then release the scheduler owners.
  xts_task_scheduler *scheduler = &scope->pool->scheduler;
  pthread_mutex_lock(&scheduler->lock);
  task_fail(scheduler);
  xts_parallel_io *lists[] = {scope->incoming, scope->active};
  for (size_t i = 0; i < 2; i++) {
    for (xts_parallel_io *io = lists[i]; io;) {
      xts_parallel_io *next = io->next;
      xts_async_cancel(loop, &io->done);
#ifdef XTS_TASK_TCP
      if (!io->file) {
        xts_async_tcp_request *req = io->request;
        xts_async_cancel(loop, &req->job);
        xts_async_cancel(loop, &req->deadline);
      }
#endif
      --scheduler->pending;
      io->task->frame.complete(&io->task->frame, false);
      io = next;
    }
  }
  pthread_mutex_unlock(&scheduler->lock);
}
