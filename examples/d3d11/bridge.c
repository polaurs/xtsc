/* Private Win32 bridge for the single-window XTS example. No extra import
   libraries, SDK installation or D3D dependency in the compiler/runtime. */
#define WIN32_LEAN_AND_MEAN
#define COBJMACROS
#define INITGUID
#include <windows.h>
#include <d3d11.h>
#include <d3dcompiler.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>

typedef struct {
  HWND window; /* borrowed, closed by XTS after demo_close */
  HMODULE d3d, compiler;
  ID3D11Device *device;
  ID3D11DeviceContext *context;
  IDXGISwapChain *chain;
  ID3D11RenderTargetView *target;
  ID3D11Buffer *vertices, *matrix;
  ID3D11VertexShader *vs;
  ID3D11PixelShader *ps;
  ID3D11InputLayout *layout;
  UINT width, height;
} Renderer;

static _Thread_local Renderer renderer;

static const char shader[] =
  "cbuffer Frame : register(b0) { column_major float4x4 transform; };\n"
  "struct Vertex { float3 position : POSITION; float3 color : COLOR; };\n"
  "struct Pixel { float4 position : SV_POSITION; float3 color : COLOR; };\n"
  "Pixel vertexMain(Vertex v) { Pixel p; p.position = mul(transform, float4(v.position, 1));"
  " p.color = v.color; return p; }\n"
  "float4 pixelMain(Pixel p) : SV_TARGET { return float4(p.color, 1); }\n";

static bool checked(const char *operation, HRESULT hr) {
  if (SUCCEEDED(hr)) return true;
  fprintf(stderr, "D3D11 %s failed (0x%08lx)\n", operation, (unsigned long)hr);
  return false;
}

static bool compile(pD3DCompile fn, const char *entry, const char *profile, ID3DBlob **code) {
  ID3DBlob *log = NULL;
  HRESULT hr = fn(shader, sizeof(shader) - 1, "triangle.hlsl", NULL, NULL, entry, profile,
                  D3DCOMPILE_ENABLE_STRICTNESS, 0, code, &log);
  if (log) {
    fwrite(ID3D10Blob_GetBufferPointer(log), 1, ID3D10Blob_GetBufferSize(log), stderr);
    ID3D10Blob_Release(log);
  }
  return checked(entry, hr);
}

void demo_close(void) {
  Renderer *r = &renderer;
  if (r->context) ID3D11DeviceContext_ClearState(r->context);
  if (r->target) ID3D11RenderTargetView_Release(r->target);
  if (r->layout) ID3D11InputLayout_Release(r->layout);
  if (r->ps) ID3D11PixelShader_Release(r->ps);
  if (r->vs) ID3D11VertexShader_Release(r->vs);
  if (r->matrix) ID3D11Buffer_Release(r->matrix);
  if (r->vertices) ID3D11Buffer_Release(r->vertices);
  if (r->chain) IDXGISwapChain_Release(r->chain);
  if (r->context) {
    ID3D11DeviceContext_Flush(r->context);
    ID3D11DeviceContext_Release(r->context);
  }
  if (r->device) ID3D11Device_Release(r->device);
  if (r->compiler) FreeLibrary(r->compiler);
  if (r->d3d) FreeLibrary(r->d3d);
  *r = (Renderer){0};
}

static bool pipeline(Renderer *r, const uint8_t *vertices) {
  pD3DCompile fn = (pD3DCompile)GetProcAddress(r->compiler, "D3DCompile");
  ID3DBlob *vs = NULL, *ps = NULL;
  bool ok = false;
  if (!fn || !compile(fn, "vertexMain", "vs_5_0", &vs)
          || !compile(fn, "pixelMain", "ps_5_0", &ps)) goto done;
  const D3D11_INPUT_ELEMENT_DESC inputs[] = {
    {"POSITION", 0, DXGI_FORMAT_R32G32B32_FLOAT, 0, 0, D3D11_INPUT_PER_VERTEX_DATA, 0},
    {"COLOR", 0, DXGI_FORMAT_R32G32B32_FLOAT, 0, 12, D3D11_INPUT_PER_VERTEX_DATA, 0}
  };
  D3D11_BUFFER_DESC vb = {.ByteWidth = 72, .Usage = D3D11_USAGE_IMMUTABLE,
                          .BindFlags = D3D11_BIND_VERTEX_BUFFER};
  D3D11_SUBRESOURCE_DATA data = {.pSysMem = vertices};
  D3D11_BUFFER_DESC cb = {.ByteWidth = 64, .Usage = D3D11_USAGE_DEFAULT,
                          .BindFlags = D3D11_BIND_CONSTANT_BUFFER};
  ok = checked("vertex shader", ID3D11Device_CreateVertexShader(r->device,
           ID3D10Blob_GetBufferPointer(vs), ID3D10Blob_GetBufferSize(vs), NULL, &r->vs))
    && checked("pixel shader", ID3D11Device_CreatePixelShader(r->device,
           ID3D10Blob_GetBufferPointer(ps), ID3D10Blob_GetBufferSize(ps), NULL, &r->ps))
    && checked("input layout", ID3D11Device_CreateInputLayout(r->device, inputs, 2,
           ID3D10Blob_GetBufferPointer(vs), ID3D10Blob_GetBufferSize(vs), &r->layout))
    && checked("vertex buffer", ID3D11Device_CreateBuffer(r->device, &vb, &data, &r->vertices))
    && checked("constant buffer", ID3D11Device_CreateBuffer(r->device, &cb, NULL, &r->matrix));
done:
  if (ps) ID3D10Blob_Release(ps);
  if (vs) ID3D10Blob_Release(vs);
  return ok;
}

/* 2 specifically means the requested driver could not create a device/chain.
   Only the interactive example can retry this failure with WARP. */
int32_t demo_open(size_t handle, uint8_t *vertices, size_t bytes, bool warp) {
  Renderer *r = &renderer;
  HWND window = (HWND)handle;
  if (r->window || !window || !vertices || bytes != 72 ||
      GetWindowThreadProcessId(window, NULL) != GetCurrentThreadId()) return 1;
  r->window = window;
  r->d3d = LoadLibraryExW(L"d3d11.dll", NULL, LOAD_LIBRARY_SEARCH_SYSTEM32);
  r->compiler = LoadLibraryExW(L"d3dcompiler_47.dll", NULL, LOAD_LIBRARY_SEARCH_SYSTEM32);
  PFN_D3D11_CREATE_DEVICE_AND_SWAP_CHAIN create = r->d3d ?
      (PFN_D3D11_CREATE_DEVICE_AND_SWAP_CHAIN)GetProcAddress(r->d3d, "D3D11CreateDeviceAndSwapChain") : NULL;
  if (!create || !r->compiler) {
    fprintf(stderr, "D3D11 or D3DCompiler_47 unavailable\n");
    demo_close();
    return 1;
  }
  DXGI_SWAP_CHAIN_DESC desc = {
    .BufferDesc.Format = DXGI_FORMAT_R8G8B8A8_UNORM, .SampleDesc.Count = 1,
    .BufferUsage = DXGI_USAGE_RENDER_TARGET_OUTPUT, .BufferCount = 2, .OutputWindow = window,
    .Windowed = TRUE, .SwapEffect = DXGI_SWAP_EFFECT_FLIP_DISCARD
  };
  D3D_FEATURE_LEVEL level = D3D_FEATURE_LEVEL_11_0;
  HRESULT hr = create(NULL, warp ? D3D_DRIVER_TYPE_WARP : D3D_DRIVER_TYPE_HARDWARE, NULL, 0,
                      &level, 1, D3D11_SDK_VERSION, &desc, &r->chain, &r->device, NULL, &r->context);
  if (!checked("device and swap chain", hr)) { demo_close(); return 2; }
  IDXGIFactory *factory = NULL;
  hr = IDXGISwapChain_GetParent(r->chain, &IID_IDXGIFactory, (void **)&factory);
  if (SUCCEEDED(hr)) {
    hr = IDXGIFactory_MakeWindowAssociation(factory, window, DXGI_MWA_NO_ALT_ENTER);
    IDXGIFactory_Release(factory);
  }
  if (!checked("window association", hr) || !pipeline(r, vertices)) {
    demo_close();
    return 1;
  }
  return 0;
}

static bool resize(Renderer *r, UINT width, UINT height) {
  /* Drop both the binding and the view before replacing the buffers. */
  ID3D11DeviceContext_OMSetRenderTargets(r->context, 0, NULL, NULL);
  if (r->target) ID3D11RenderTargetView_Release(r->target);
  r->target = NULL;
  if (!checked("resize", IDXGISwapChain_ResizeBuffers(r->chain, 0, width, height,
                                                      DXGI_FORMAT_UNKNOWN, 0))) return false;
  ID3D11Texture2D *buffer = NULL;
  if (!checked("back buffer", IDXGISwapChain_GetBuffer(r->chain, 0,
                                  &IID_ID3D11Texture2D, (void **)&buffer))) return false;
  HRESULT hr = ID3D11Device_CreateRenderTargetView(r->device, (ID3D11Resource *)buffer, NULL, &r->target);
  ID3D11Texture2D_Release(buffer);
  if (!checked("render target", hr)) return false;
  r->width = width;
  r->height = height;
  return true;
}

bool demo_clear(uint32_t width, uint32_t height, float red, float green, float blue) {
  Renderer *r = &renderer;
  if (!r->chain || !width || !height) return false;
  if ((!r->target || width != r->width || height != r->height) && !resize(r, width, height)) return false;
  D3D11_VIEWPORT viewport = {.Width = (float)width, .Height = (float)height, .MaxDepth = 1};
  const float color[] = {red, green, blue, 1};
  ID3D11DeviceContext_RSSetViewports(r->context, 1, &viewport);
  /* A successful flip unbinds the back buffer. Bind it on every frame. */
  ID3D11DeviceContext_OMSetRenderTargets(r->context, 1, &r->target, NULL);
  ID3D11DeviceContext_ClearRenderTargetView(r->context, r->target, color);
  return true;
}

bool demo_triangle(uint8_t *matrix, size_t bytes) {
  Renderer *r = &renderer;
  if (!r->target || !matrix || bytes != 64) return false;
  ID3D11DeviceContext *ctx = r->context;
  const UINT stride = 24, offset = 0;
  ID3D11DeviceContext_UpdateSubresource(ctx, (ID3D11Resource *)r->matrix, 0, NULL, matrix, 0, 0);
  ID3D11DeviceContext_IASetInputLayout(ctx, r->layout);
  ID3D11DeviceContext_IASetVertexBuffers(ctx, 0, 1, &r->vertices, &stride, &offset);
  ID3D11DeviceContext_IASetPrimitiveTopology(ctx, D3D11_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
  ID3D11DeviceContext_VSSetConstantBuffers(ctx, 0, 1, &r->matrix);
  ID3D11DeviceContext_VSSetShader(ctx, r->vs, NULL, 0);
  ID3D11DeviceContext_PSSetShader(ctx, r->ps, NULL, 0);
  ID3D11DeviceContext_Draw(ctx, 3, 0);
  return true;
}

int32_t demo_present(void) {
  Renderer *r = &renderer;
  if (!r->target) return -1;
  HRESULT hr = IDXGISwapChain_Present(r->chain, 1, 0);
  if (hr == DXGI_STATUS_OCCLUDED) return 1;
  return checked("present", hr) ? 0 : -1;
}
