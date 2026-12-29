use std::fmt::Write as _;
use std::fs;
use std::io::{BufRead, BufReader, BufWriter, Read, Write};
use std::path::{Path, PathBuf};
use std::time::Instant;

use xtsc::diagnostic::{CompileError, Diagnostic, SourceFile};
use xtsc::driver::{
    BuildOptions, CheckSession, Emit, Optimization, check, compile, compile_and_run,
};
use xtsc::format::{LintIssue, format_source, lint_source, write_source_atomically};
use xtsc::loader::resolve_input;
use xtsc::typecheck::InferredLocal;

const FMT_USAGE: &str = "xtsc fmt [--check | --stdin] <input.xts>";
const LINT_USAGE: &str = "xtsc lint [--json] <input.xts>";

fn main() {
    match run() {
        Ok(0) => {}
        Ok(code) => std::process::exit(code),
        Err(error) => {
            if !error.is_empty() {
                eprintln!("{error}");
            }
            std::process::exit(if error.starts_with("usage:") { 2 } else { 1 });
        }
    }
}

fn run() -> Result<i32, String> {
    let mut argv = std::env::args_os().skip(1).peekable();
    let subcommand = match argv.peek().and_then(|argument| argument.to_str()) {
        Some("run" | "fmt" | "lint" | "check-server" | "init") => argv
            .next()
            .expect("peeked subcommand")
            .into_string()
            .map_err(|_| "subcommand must be valid UTF-8".to_owned())?,
        _ => "build".to_owned(),
    };
    if subcommand == "fmt" || subcommand == "lint" {
        let arguments = argv
            .map(|argument| {
                argument
                    .into_string()
                    .map_err(|_| "compiler arguments must be valid UTF-8".to_owned())
            })
            .collect::<Result<Vec<_>, _>>()?;
        return if subcommand == "fmt" {
            run_format(&arguments)
        } else {
            run_lint(&arguments)
        };
    }
    if subcommand == "init" {
        let arguments = argv
            .map(|argument| {
                argument
                    .into_string()
                    .map_err(|_| "compiler arguments must be valid UTF-8".to_owned())
            })
            .collect::<Result<Vec<_>, _>>()?;
        return run_init(&arguments);
    }
    if subcommand == "check-server" {
        let arguments = argv
            .map(|argument| {
                argument
                    .into_string()
                    .map_err(|_| "compiler arguments must be valid UTF-8".to_owned())
            })
            .collect::<Result<Vec<_>, _>>()?;
        return run_check_server(&arguments);
    }
    let launch = subcommand == "run";
    let arguments = argv
        .by_ref()
        .take_while(|argument| !launch || argument != "--")
        .map(|argument| {
            argument
                .into_string()
                .map_err(|_| "compiler arguments must be valid UTF-8".to_owned())
        })
        .collect::<Result<Vec<_>, _>>()?;
    let program_arguments = launch.then(|| argv.collect::<Vec<_>>());

    let mut input = None;
    let mut output = None;
    let mut emit = Emit::Executable;
    let mut optimization = Optimization::Debug;
    let mut keep_c = false;
    let mut compiler = std::env::var("XTSC_CC").unwrap_or_else(|_| "clang".to_owned());
    let mut verbose = false;
    let mut cache = true;
    let mut cache_dir = None;
    let mut check_only = false;
    let mut lex_only = false;
    let mut completion_cursor = None;
    let mut json = false;
    let mut position = 0;

    while position < arguments.len() {
        let argument = &arguments[position];
        match argument.as_str() {
            "-h" | "--help" => {
                print_help();
                return Ok(0);
            }
            "-V" | "--version" => {
                println!("xtsc {}", env!("CARGO_PKG_VERSION"));
                return Ok(0);
            }
            "-o" | "--output" => {
                position += 1;
                output = Some(PathBuf::from(required_value(
                    &arguments, position, argument,
                )?));
            }
            "-c" => emit = Emit::Object,
            "--emit" => {
                position += 1;
                emit = parse_emit(required_value(&arguments, position, argument)?)?;
            }
            "--release" => optimization = Optimization::Release,
            "-O0" => optimization = Optimization::Debug,
            "-O1" | "-O2" | "-O3" => optimization = Optimization::Release,
            "--keep-c" => keep_c = true,
            "--verbose" => verbose = true,
            "--no-cache" => cache = false,
            "--check" => check_only = true,
            "--lex" => lex_only = true,
            "--complete" => {
                position += 1;
                completion_cursor = Some(
                    required_value(&arguments, position, argument)?
                        .parse::<usize>()
                        .map_err(|_| {
                            "option `--complete` requires a UTF-8 byte offset".to_owned()
                        })?,
                );
            }
            "--json" => json = true,
            "--cache-dir" => {
                position += 1;
                cache_dir = Some(parse_cache_dir(required_value(
                    &arguments, position, argument,
                )?)?);
            }
            "--cc" => {
                position += 1;
                compiler = required_value(&arguments, position, argument)?.to_owned();
            }
            _ if argument.starts_with("--emit=") => {
                emit = parse_emit(&argument["--emit=".len()..])?;
            }
            _ if argument.starts_with("--cc=") => {
                compiler = argument["--cc=".len()..].to_owned();
            }
            _ if argument.starts_with("--cache-dir=") => {
                cache_dir = Some(parse_cache_dir(&argument["--cache-dir=".len()..])?);
            }
            _ if argument == "--diagnostics=json" => json = true,
            _ if argument.starts_with('-') => {
                return Err(format!("unknown option `{argument}`"));
            }
            _ => {
                if input.replace(PathBuf::from(argument)).is_some() {
                    return Err(format!("unexpected extra input `{argument}`"));
                }
            }
        }
        position += 1;
    }

    let Some(input) = input else {
        let usage = if launch {
            "usage: xtsc run <input.xts> [build options] [-- <program args>...]"
        } else {
            "usage: xtsc <input.xts> [-o output] [--emit=exe|obj|dylib|c|decl] [--release] [--check] [--json] [--no-cache]\n       xtsc fmt [--check | --stdin] <input.xts>\n       xtsc lint [--json] <input.xts>\n       xtsc init [directory]"
        };
        return Err(usage.to_owned());
    };
    if launch {
        if check_only || lex_only || completion_cursor.is_some() || json || emit != Emit::Executable
        {
            return Err("`xtsc run` requires an executable build".to_owned());
        }
        if output.is_some() || keep_c {
            return Err("`xtsc run` uses a temporary executable; use a regular build with `--output` or `--keep-c` to save artifacts".to_owned());
        }
    }
    if let Some(cursor) = completion_cursor {
        if check_only || lex_only || output.is_some() || !json {
            return Err(
                "`--complete` requires `--json` and cannot be combined with --check, --lex or --output"
                    .to_owned(),
            );
        }
        let mut text = String::new();
        std::io::stdin()
            .read_to_string(&mut text)
            .map_err(|error| format!("cannot read completion source from stdin: {error}"))?;
        if !text.is_char_boundary(cursor) {
            return Err("completion offset must be a UTF-8 boundary within the source".to_owned());
        }
        println!("{}", xtsc::completion::render(&input, &text, cursor));
        return Ok(0);
    }
    if lex_only {
        if check_only || output.is_some() || !json {
            return Err(
                "`--lex` requires `--json` and cannot be combined with --check or --output"
                    .to_owned(),
            );
        }
        let source = resolve_input(&input)
            .map_err(|error| format!("cannot open `{}`: {error}", input.display()))?;
        let text = std::fs::read_to_string(&source)
            .map_err(|error| format!("cannot read `{}`: {error}", source.display()))?;
        let result = xtsc::lexer::lex(0, &text);
        let success = result.is_ok();
        print!("{}", xtsc::lex_protocol::render(result));
        return if success { Ok(0) } else { Err(String::new()) };
    }
    if json && !check_only {
        return Err("option `--json` requires `--check`, `--lex` or `--complete`".to_owned());
    }
    if check_only {
        if output.is_some() {
            return Err("option `--output` cannot be used with `--check`".to_owned());
        }
        return run_check(&input, json).map(|()| 0);
    }
    let output = output.unwrap_or_else(|| default_output(&input, emit));
    let options = BuildOptions {
        input,
        output,
        emit,
        optimization,
        keep_c,
        compiler,
        verbose,
        cache,
        cache_dir,
    };
    if let Some(arguments) = program_arguments {
        let status = compile_and_run(options, &arguments).map_err(|error| error.message)?;
        return Ok(program_exit_code(status));
    }
    let result = compile(&options).map_err(|error| error.message)?;
    if result.cached {
        println!("built {} (cached)", result.output.display());
    } else {
        println!("built {}", result.output.display());
    }
    if let Some(header) = result.header {
        println!("header {}", header.display());
    }
    Ok(0)
}

fn print_init_help() {
    println!(
        "xtsc init - create an XTS project\n\n\
         Usage: xtsc init [directory]\n\n\
         Creates main.xts, README.md and .gitignore in an empty directory.\n\
         The current directory is initialized when no directory is given."
    );
}

fn run_init(arguments: &[String]) -> Result<i32, String> {
    let mut target: Option<&str> = None;
    for argument in arguments {
        match argument.as_str() {
            "-h" | "--help" => {
                print_init_help();
                return Ok(0);
            }
            value if value.starts_with('-') => {
                return Err(format!(
                    "usage: xtsc init [directory]\nunknown `init` option `{value}`"
                ));
            }
            "" => {
                return Err(
                    "usage: xtsc init [directory]\nproject directory must not be empty".to_owned(),
                );
            }
            value if target.is_some() => {
                return Err(format!(
                    "usage: xtsc init [directory]\nunexpected extra input `{value}`"
                ));
            }
            value => target = Some(value),
        }
    }
    let target = target.unwrap_or(".");
    xtsc::init::initialize(Path::new(target)).map_err(|error| format!("error: {error}"))?;
    println!("Initialized XTS project in {target}");
    Ok(0)
}

fn run_format(arguments: &[String]) -> Result<i32, String> {
    let mut stdin = false;
    let mut check = false;
    let mut input = None;

    for argument in arguments {
        match argument.as_str() {
            "-h" | "--help" => {
                println!(
                    "xtsc fmt - format XTS source\n\n\
                     Usage: xtsc fmt <input.xts>\n\
                            xtsc fmt --stdin <source via standard input>\n\
                            xtsc fmt --check <input.xts>\n\n\
                     Rules: two-space block indentation, no trailing whitespace,\n\
                            at most one empty line, one final newline."
                );
                return Ok(0);
            }
            "--stdin" => stdin = true,
            "--check" => check = true,
            value if value.starts_with('-') => {
                return Err(format!(
                    "usage: {FMT_USAGE}\nunknown `fmt` option `{value}`"
                ));
            }
            value => {
                if input.replace(PathBuf::from(value)).is_some() {
                    return Err(format!(
                        "usage: {FMT_USAGE}\nunexpected extra input `{value}`"
                    ));
                }
            }
        }
    }
    if stdin && check {
        return Err(format!(
            "usage: {FMT_USAGE}\n`fmt --stdin` cannot be combined with `--check`"
        ));
    }
    if stdin && input.is_some() {
        return Err(format!(
            "usage: {FMT_USAGE}\n`fmt --stdin` does not accept an input file"
        ));
    }
    if !stdin && input.is_none() {
        return Err(format!("usage: {FMT_USAGE}"));
    }
    if stdin {
        let mut text = String::new();
        std::io::stdin()
            .read_to_string(&mut text)
            .map_err(|error| format!("cannot read source from stdin: {error}"))?;
        let formatted = format_source(&text)
            .map_err(|error| render_source_error(Path::new("<stdin>"), &text, error))?;
        print!("{formatted}");
        return Ok(0);
    }

    let input = input.expect("validated input");
    let source = resolve_input(&input)
        .map_err(|error| format!("cannot open `{}`: {error}", input.display()))?;
    let text = fs::read_to_string(&source)
        .map_err(|error| format!("cannot read `{}`: {error}", source.display()))?;
    let formatted =
        format_source(&text).map_err(|error| render_source_error(&input, &text, error))?;
    if check {
        if formatted == text {
            println!("formatted {}", input.display());
            return Ok(0);
        }
        println!("would format {}", input.display());
        return Ok(1);
    }
    if formatted != text {
        write_source_atomically(&source, &formatted)
            .map_err(|error| format!("cannot write `{}`: {error}", source.display()))?;
    }
    println!("formatted {}", input.display());
    Ok(0)
}

fn run_lint(arguments: &[String]) -> Result<i32, String> {
    let mut json = false;
    let mut input = None;
    for argument in arguments {
        match argument.as_str() {
            "-h" | "--help" => {
                println!(
                    "xtsc lint - report canonical formatting issues\n\n\
                     Usage: xtsc lint [--json] <input.xts>\n\n\
                     Lint covers formatter-owned style rules. Use `xtsc --check` for\n\
                     syntax, types and ABI errors."
                );
                return Ok(0);
            }
            "--json" => json = true,
            value if value.starts_with('-') => {
                return Err(format!(
                    "usage: {LINT_USAGE}\nunknown `lint` option `{value}`"
                ));
            }
            value => {
                if input.replace(PathBuf::from(value)).is_some() {
                    return Err(format!(
                        "usage: {LINT_USAGE}\nunexpected extra input `{value}`"
                    ));
                }
            }
        }
    }
    let Some(input) = input else {
        return Err(format!("usage: {LINT_USAGE}"));
    };
    let source = resolve_input(&input)
        .map_err(|error| format!("cannot open `{}`: {error}", input.display()))?;
    let text = fs::read_to_string(&source)
        .map_err(|error| format!("cannot read `{}`: {error}", source.display()))?;
    let issues = match lint_source(&text) {
        Ok(issues) => issues,
        Err(diagnostic) if json => {
            print!(
                "{}",
                render_lint_json(&input, &text, None, Some(&diagnostic))
            );
            return Ok(1);
        }
        Err(diagnostic) => return Err(render_source_error(&input, &text, diagnostic)),
    };

    if json {
        print!("{}", render_lint_json(&input, &text, Some(&issues), None));
    } else {
        for issue in &issues {
            println!(
                "{}:{}:{}: warning: {} [{}]",
                input.display(),
                issue.span.line,
                issue.span.column,
                issue.message,
                issue.code
            );
        }
    }
    Ok(if issues.is_empty() { 0 } else { 1 })
}

fn render_source_error(path: &Path, text: &str, diagnostic: Diagnostic) -> String {
    let source = SourceFile {
        path: path.to_path_buf(),
        text: text.to_owned(),
    };
    CompileError::one(diagnostic)
        .render(&[source])
        .trim_end()
        .to_owned()
}

fn render_lint_json(
    input: &Path,
    text: &str,
    issues: Option<&[LintIssue]>,
    diagnostic: Option<&Diagnostic>,
) -> String {
    let input_path = absolute_display_path(input);
    let source = SourceFile {
        path: PathBuf::from(&input_path),
        text: text.to_owned(),
    };
    let rendered = RenderSource::new(&source);
    let mut output = String::new();
    writeln!(&mut output, "{{").unwrap();
    writeln!(&mut output, "  \"version\": 1,").unwrap();
    let success = diagnostic.is_none() && issues.is_some_and(<[LintIssue]>::is_empty);
    writeln!(&mut output, "  \"success\": {success},").unwrap();
    writeln!(&mut output, "  \"diagnostics\": [").unwrap();
    let mut emitted = 0;
    if let Some(diagnostic) = diagnostic {
        let (line, column, end_line, end_column) = diagnostic
            .span
            .map(|span| {
                let (end_line, end_column) = rendered.position(span.end);
                (span.line, span.column, end_line, end_column)
            })
            .unwrap_or((1, 1, 1, 2));
        writeln!(
            &mut output,
            "    {{\"path\": {}, \"line\": {line}, \"column\": {column}, \"endLine\": {end_line}, \"endColumn\": {end_column}, \"severity\": \"error\", \"code\": \"parse\", \"message\": {}}}",
            rendered.path_json,
            json_string(&diagnostic.message)
        )
        .unwrap();
        emitted += 1;
    }
    if let Some(issues) = issues {
        for issue in issues {
            if emitted > 0 {
                output.push_str(",\n");
            }
            let (end_line, end_column) = rendered.position(issue.span.end);
            write!(
                &mut output,
                "    {{\"path\": {}, \"line\": {}, \"column\": {}, \"endLine\": {end_line}, \"endColumn\": {end_column}, \"severity\": \"warning\", \"code\": {}, \"message\": {}}}",
                rendered.path_json,
                issue.span.line,
                issue.span.column,
                json_string(issue.code),
                json_string(&issue.message)
            )
            .unwrap();
            emitted += 1;
        }
        if emitted > 0 {
            output.push('\n');
        }
    }
    writeln!(&mut output, "  ],").unwrap();
    writeln!(&mut output, "  \"hints\": []").unwrap();
    writeln!(&mut output, "}}").unwrap();
    output
}

fn program_exit_code(status: std::process::ExitStatus) -> i32 {
    #[cfg(unix)]
    {
        use std::os::unix::process::ExitStatusExt;

        if let Some(signal) = status.signal() {
            return 128 + signal;
        }
    }
    status.code().unwrap_or(1)
}

fn run_check_server(arguments: &[String]) -> Result<i32, String> {
    if !arguments.is_empty() {
        return Err("usage: xtsc check-server".to_owned());
    }

    let stdin = std::io::stdin();
    let stdout = std::io::stdout();
    let mut reader = BufReader::new(stdin.lock());
    let mut writer = BufWriter::new(stdout.lock());
    writeln!(&mut writer, "XTS-CHECK-SERVER 2")
        .and_then(|()| writer.flush())
        .map_err(|error| format!("cannot start check server: {error}"))?;

    let mut session = CheckSession::new();
    let debug = std::env::var_os("XTSC_CHECK_DEBUG").is_some();
    let mut line = String::new();
    loop {
        line.clear();
        let bytes = reader
            .read_line(&mut line)
            .map_err(|error| format!("cannot read check request: {error}"))?;
        if bytes == 0 {
            return Ok(0);
        }
        let request = line.trim_end_matches(['\r', '\n']);
        let mut fields = request.split(' ');
        let Some(mode) = fields.next() else {
            return Err("malformed check request".to_owned());
        };
        let Some(id) = fields.next() else {
            return Err("malformed check request: expected `<mode> <id> <hex-path>`".to_owned());
        };
        let Some(encoded_path) = fields.next() else {
            return Err("malformed check request: expected `<mode> <id> <hex-path>`".to_owned());
        };
        if fields.next().is_some() || (mode != "check" && mode != "lint") {
            return Err(
                "malformed check request: expected `check|lint <id> <hex-path>`".to_owned(),
            );
        }
        let id = id
            .parse::<u64>()
            .map_err(|_| format!("malformed check request id `{id}`"))?;
        let path = match decode_hex_path(encoded_path) {
            Ok(path) => path,
            Err(message) => {
                write_check_response(&mut writer, id, &render_protocol_error(&message))?;
                continue;
            }
        };
        let request_started = Instant::now();
        let payload = if mode == "lint" {
            render_lint_server_json(&path)
        } else {
            match session.check_hints(&path) {
                Ok(checked) => {
                    if debug {
                        eprintln!(
                            "check {id}: reused {}/{} functions; load {:.1} ms, check {:.1} ms, total {:.1} ms",
                            checked.reused_functions,
                            checked.function_count,
                            checked.load_micros as f64 / 1000.0,
                            checked.check_micros as f64 / 1000.0,
                            request_started.elapsed().as_secs_f64() * 1000.0,
                        );
                    }
                    render_check_json(true, &[], &checked.sources, &checked.hints, &path)
                }
                Err(error) => {
                    render_check_json(false, &error.diagnostics, &error.sources, &[], &path)
                }
            }
        };
        write_check_response(&mut writer, id, &payload)?;
    }
}

fn write_check_response(writer: &mut impl Write, id: u64, payload: &str) -> Result<(), String> {
    writeln!(writer, "{id} {}", payload.len())
        .and_then(|()| writer.write_all(payload.as_bytes()))
        .and_then(|()| writer.write_all(b"\n"))
        .and_then(|()| writer.flush())
        .map_err(|error| format!("cannot write check response: {error}"))
}

fn decode_hex_path(encoded: &str) -> Result<PathBuf, String> {
    if encoded.is_empty() {
        return Err("check request path must not be empty".to_owned());
    }
    if !encoded.len().is_multiple_of(2) {
        return Err("check request path has an odd number of hex digits".to_owned());
    }
    let mut bytes = Vec::with_capacity(encoded.len() / 2);
    for pair in encoded.as_bytes().chunks_exact(2) {
        let high = decode_hex_digit(pair[0])
            .ok_or_else(|| "check request path contains a non-hex digit".to_owned())?;
        let low = decode_hex_digit(pair[1])
            .ok_or_else(|| "check request path contains a non-hex digit".to_owned())?;
        bytes.push((high << 4) | low);
    }
    let path =
        String::from_utf8(bytes).map_err(|_| "check request path is not valid UTF-8".to_owned())?;
    Ok(PathBuf::from(path))
}

fn decode_hex_digit(byte: u8) -> Option<u8> {
    match byte {
        b'0'..=b'9' => Some(byte - b'0'),
        b'a'..=b'f' => Some(byte - b'a' + 10),
        b'A'..=b'F' => Some(byte - b'A' + 10),
        _ => None,
    }
}

fn render_protocol_error(message: &str) -> String {
    render_check_json(
        false,
        &[Diagnostic::global(message)],
        &[],
        &[],
        Path::new("<check-server>"),
    )
}

fn render_lint_server_json(input: &Path) -> String {
    let source = match resolve_input(input) {
        Ok(source) => source,
        Err(error) => {
            return render_protocol_error(&format!("cannot open `{}`: {error}", input.display()));
        }
    };
    let text = match fs::read_to_string(&source) {
        Ok(text) => text,
        Err(error) => {
            return render_protocol_error(&format!("cannot read `{}`: {error}", source.display()));
        }
    };
    match lint_source(&text) {
        Ok(issues) => render_lint_json(input, &text, Some(&issues), None),
        Err(diagnostic) => render_lint_json(input, &text, None, Some(&diagnostic)),
    }
}

fn run_check(input: &Path, json: bool) -> Result<(), String> {
    match check(input) {
        Ok(checked) => {
            if json {
                let hints = checked.program.inferred_locals();
                print!(
                    "{}",
                    render_check_json(true, &[], &checked.sources, &hints, input)
                );
            } else {
                println!("checked {}", input.display());
            }
            Ok(())
        }
        Err(error) if json => {
            print!(
                "{}",
                render_check_json(false, &error.diagnostics, &error.sources, &[], input)
            );
            Err(String::new())
        }
        Err(error) => {
            let rendered = CompileError::many(error.diagnostics).render(&error.sources);
            Err(rendered.trim_end().to_owned())
        }
    }
}

fn render_check_json(
    success: bool,
    diagnostics: &[Diagnostic],
    sources: &[SourceFile],
    hints: &[InferredLocal],
    input: &Path,
) -> String {
    let input_path = absolute_display_path(input);
    let input_path_json = json_string(&input_path);
    let rendered_sources = sources.iter().map(RenderSource::new).collect::<Vec<_>>();
    let mut output = String::new();
    writeln!(&mut output, "{{").unwrap();
    writeln!(&mut output, "  \"version\": 1,").unwrap();
    writeln!(&mut output, "  \"success\": {success},").unwrap();
    writeln!(&mut output, "  \"diagnostics\": [").unwrap();
    for (index, diagnostic) in diagnostics.iter().enumerate() {
        let (path, line, column, end_line, end_column) = match diagnostic.span {
            Some(span) => {
                let source = rendered_sources.get(span.source_id);
                let path = source
                    .map(|source| source.path_json.as_str())
                    .unwrap_or(input_path_json.as_str());
                let (end_line, end_column) = source
                    .map(|source| source.position(span.end))
                    .unwrap_or((span.line, span.column + 1));
                let (end_line, end_column) = if end_line == span.line && end_column <= span.column {
                    (span.line, span.column + 1)
                } else {
                    (end_line, end_column)
                };
                (
                    path.to_owned(),
                    span.line,
                    span.column,
                    end_line,
                    end_column,
                )
            }
            None => (input_path_json.clone(), 1, 1, 1, 2),
        };
        let comma = if index + 1 == diagnostics.len() {
            ""
        } else {
            ","
        };
        let code = diagnostic.code.map_or_else(String::new, |code| {
            format!("\"code\": {}, ", json_string(code))
        });
        writeln!(
            &mut output,
            "    {{\"path\": {}, \"line\": {line}, \"column\": {column}, \"endLine\": {end_line}, \"endColumn\": {end_column}, {code}\"message\": {}}}{comma}",
            path,
            json_string(&diagnostic.message)
        )
        .unwrap();
    }
    writeln!(&mut output, "  ],").unwrap();
    writeln!(&mut output, "  \"hints\": [").unwrap();
    let mut emitted_hints = 0;
    for hint in hints {
        let Some(source) = rendered_sources.get(hint.name_span.source_id) else {
            continue;
        };
        let (line, column) = source.position(hint.name_span.end);
        let comma = if emitted_hints == 0 { "" } else { "," };
        if emitted_hints > 0 {
            output.push('\n');
        }
        writeln!(
            &mut output,
            "    {comma}{{\"path\": {}, \"line\": {line}, \"column\": {column}, \"label\": {}}}",
            source.path_json,
            json_string(&format!(": {}", hint.ty.display_name()))
        )
        .unwrap();
        emitted_hints += 1;
    }
    writeln!(&mut output, "  ]").unwrap();
    writeln!(&mut output, "}}").unwrap();
    output
}

struct RenderSource<'a> {
    path_json: String,
    text: &'a str,
    line_starts: Vec<usize>,
}

impl<'a> RenderSource<'a> {
    fn new(source: &'a SourceFile) -> Self {
        let mut line_starts = vec![0];
        for (index, byte) in source.text.bytes().enumerate() {
            if byte == b'\n' {
                line_starts.push(index + 1);
            }
        }
        Self {
            path_json: json_string(&source.display_path()),
            text: &source.text,
            line_starts,
        }
    }

    fn position(&self, offset: usize) -> (usize, usize) {
        let offset = offset.min(self.text.len());
        let line_index = self
            .line_starts
            .partition_point(|line_start| *line_start <= offset)
            .saturating_sub(1);
        let line_start = self.line_starts[line_index];
        let column = self.text[line_start..offset].chars().count() + 1;
        (line_index + 1, column)
    }
}

fn absolute_display_path(path: &Path) -> String {
    path.canonicalize()
        .ok()
        .or_else(|| {
            path.is_absolute().then(|| path.to_path_buf()).or_else(|| {
                std::env::current_dir()
                    .ok()
                    .map(|directory| directory.join(path))
            })
        })
        .unwrap_or_else(|| path.to_path_buf())
        .display()
        .to_string()
}

fn json_string(value: &str) -> String {
    let mut output = String::from("\"");
    for character in value.chars() {
        match character {
            '"' => output.push_str("\\\""),
            '\\' => output.push_str("\\\\"),
            '\n' => output.push_str("\\n"),
            '\r' => output.push_str("\\r"),
            '\t' => output.push_str("\\t"),
            character if character.is_control() => {
                write!(&mut output, "\\u{:04x}", character as u32).unwrap();
            }
            character => output.push(character),
        }
    }
    output.push('"');
    output
}

fn required_value<'a>(
    arguments: &'a [String],
    position: usize,
    option: &str,
) -> Result<&'a str, String> {
    arguments
        .get(position)
        .map(String::as_str)
        .ok_or_else(|| format!("option `{option}` requires a value"))
}

fn parse_emit(value: &str) -> Result<Emit, String> {
    match value {
        "exe" | "executable" => Ok(Emit::Executable),
        "obj" | "object" => Ok(Emit::Object),
        "dylib" | "dynamiclib" => Ok(Emit::Dylib),
        "dll" if cfg!(windows) => Ok(Emit::Dylib),
        "c" => Ok(Emit::C),
        "decl" => Ok(Emit::Declaration),
        other => Err(format!(
            "unknown emit kind `{other}`; expected `exe`, `obj`, `dylib`, `c` or `decl`"
        )),
    }
}

fn parse_cache_dir(value: &str) -> Result<PathBuf, String> {
    if value.is_empty() {
        return Err("option `--cache-dir` requires a non-empty path".to_owned());
    }
    Ok(PathBuf::from(value))
}

fn default_output(input: &std::path::Path, emit: Emit) -> PathBuf {
    match emit {
        Emit::Executable => input.with_extension(std::env::consts::EXE_EXTENSION),
        Emit::Object if cfg!(windows) => input.with_extension("obj"),
        Emit::Dylib if cfg!(windows) => input.with_extension("dll"),
        Emit::Object => input.with_extension("o"),
        Emit::Dylib => input.with_extension("dylib"),
        Emit::C => input.with_extension("c"),
        Emit::Declaration => input.with_extension("d.xts"),
    }
}

fn print_help() {
    println!(
        "xtsc - XTS native compiler\n\n\
         Usage: xtsc <input.xts> [options]\n\
                xtsc run <input.xts> [build options] [-- <program args>...]\n\
                xtsc init [directory]\n\
                xtsc fmt [--check | --stdin] <input.xts>\n\
                xtsc lint [--json] <input.xts>\n\
                xtsc check-server\n\n\
         Options:\n\
           -o, --output <path>    Output path\n\
           -c, --emit=obj         Emit a relocatable object file\n\
               --emit=exe         Emit an executable (default)\n\
               --emit=dylib       Emit a dynamic library (.dylib on macOS, .dll on Windows)\n\
               --emit=c           Emit generated C source\n\
               --emit=decl        Emit XTS ABI declarations (default: <input>.d.xts)\n\
               --check            Parse and type-check without code generation\n\
               --lex --json       Dump tokens and spans for bootstrap comparison\n\
               --complete <byte> --json  Complete namespace members using source from stdin\n\
               --json             With --check, print structured JSON diagnostics and inferred types\n\
               --release          Compile with -O2 (development default: -O0)\n\
               --keep-c           Keep generated C next to the output\n\
               --cc <path>        C compiler (default: clang, or XTSC_CC)\n\
               --no-cache         Disable the content-addressed build cache\n\
               --cache-dir <path> Cache directory (default: XTSC_CACHE_DIR or the system temp directory)\n\
               --verbose          Show C compiler diagnostics\n\
           -h, --help             Show this help\n\
           -V, --version          Show version"
    );
}

#[cfg(test)]
mod tests {
    use super::RenderSource;
    use xtsc::diagnostic::{SourceFile, Span, span_end_position};

    #[test]
    fn precomputed_line_starts_match_the_reference_end_position() {
        for text in [
            "",
            "a",
            "a\n",
            "a\r\nb\n",
            "é😀\n世界\n",
            "first\nsecond\nthird",
        ] {
            let source = SourceFile {
                path: "probe.xts".into(),
                text: text.to_owned(),
            };
            let rendered = RenderSource::new(&source);
            for end in (0..=text.len()).filter(|end| text.is_char_boundary(*end)) {
                let expected = span_end_position(
                    &source,
                    Span {
                        end,
                        ..Span::default()
                    },
                );
                assert_eq!(rendered.position(end), expected, "{text:?} at {end}");
            }
        }
    }
}
