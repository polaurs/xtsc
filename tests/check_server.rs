use std::fs;
use std::io::{BufRead, BufReader, Read, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{SystemTime, UNIX_EPOCH};

static NEXT_TEMP: AtomicU64 = AtomicU64::new(0);

struct Server {
    child: Child,
    stdin: ChildStdin,
    stdout: BufReader<std::process::ChildStdout>,
}

impl Server {
    fn start() -> Self {
        let mut child = Command::new(env!("CARGO_BIN_EXE_xtsc"))
            .arg("check-server")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .unwrap();
        let stdin = child.stdin.take().unwrap();
        let stdout = BufReader::new(child.stdout.take().unwrap());
        let mut server = Self {
            child,
            stdin,
            stdout,
        };
        assert_eq!(server.read_line(), "XTS-CHECK-SERVER 2");
        server
    }

    fn request(&mut self, id: u64, path: &Path) -> String {
        self.request_mode("check", id, path)
    }

    fn request_mode(&mut self, mode: &str, id: u64, path: &Path) -> String {
        let encoded = path
            .to_string_lossy()
            .as_bytes()
            .iter()
            .map(|byte| format!("{byte:02x}"))
            .collect::<String>();
        writeln!(&mut self.stdin, "{mode} {id} {encoded}").unwrap();
        self.stdin.flush().unwrap();

        let header = self.read_line();
        let (response_id, length) = header.split_once(' ').unwrap();
        assert_eq!(response_id.parse::<u64>().unwrap(), id);
        let length = length.parse::<usize>().unwrap();
        let mut payload = vec![0; length];
        self.stdout.read_exact(&mut payload).unwrap();
        let mut newline = [0];
        self.stdout.read_exact(&mut newline).unwrap();
        assert_eq!(newline, [b'\n']);
        String::from_utf8(payload).unwrap()
    }

    fn send_raw(&mut self, line: &str) -> String {
        writeln!(&mut self.stdin, "{line}").unwrap();
        self.stdin.flush().unwrap();
        let header = self.read_line();
        let (_, length) = header.split_once(' ').unwrap();
        let length = length.parse::<usize>().unwrap();
        let mut payload = vec![0; length];
        self.stdout.read_exact(&mut payload).unwrap();
        self.stdout.read_exact(&mut [0]).unwrap();
        String::from_utf8(payload).unwrap()
    }

    fn read_line(&mut self) -> String {
        let mut line = String::new();
        self.stdout.read_line(&mut line).unwrap();
        line.trim_end_matches(['\r', '\n']).to_owned()
    }
}

impl Drop for Server {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

fn temporary_directory(name: &str) -> PathBuf {
    let nonce = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap()
        .as_nanos();
    let sequence = NEXT_TEMP.fetch_add(1, Ordering::Relaxed);
    let directory = std::env::temp_dir().join(format!(
        "xtsc-check-server-{name}-{}-{nonce}-{sequence}",
        std::process::id()
    ));
    fs::create_dir_all(&directory).unwrap();
    directory
}

fn one_shot(path: &Path) -> String {
    let output = Command::new(env!("CARGO_BIN_EXE_xtsc"))
        .args(["--check", "--json"])
        .arg(path)
        .output()
        .unwrap();
    String::from_utf8(output.stdout).unwrap()
}

fn one_shot_lint(path: &Path) -> String {
    let output = Command::new(env!("CARGO_BIN_EXE_xtsc"))
        .args(["lint", "--json"])
        .arg(path)
        .output()
        .unwrap();
    String::from_utf8(output.stdout).unwrap()
}

#[test]
fn check_server_reuses_frontend_without_returning_stale_diagnostics() {
    let directory = temporary_directory("reload");
    let leaf = directory.join("leaf.xts");
    let main = directory.join("main file.xts");
    fs::write(&leaf, "export fn answer(): u32 { return 7; }\n").unwrap();
    fs::write(
        &main,
        "import { answer } from \"./leaf\";\nfn main(): i32 { let value: u32 = answer(); return value as i32; }\n",
    )
    .unwrap();

    let mut server = Server::start();
    let first = server.request(1, &main);
    assert_eq!(first, one_shot(&main));
    assert!(first.contains("\"success\": true"), "{first}");

    fs::write(
        &main,
        "import { answer } from \"./leaf\";\nfn main(): i32 { let value: string = answer(); return 0; }\n",
    )
    .unwrap();
    let second = server.request(2, &main);
    assert_eq!(second, one_shot(&main));
    assert!(second.contains("\"success\": false"), "{second}");
    assert!(second.contains("main file.xts"), "{second}");

    fs::write(
        &main,
        "import { answer } from \"./leaf\";\nfn main(): i32 { let value: u32 = answer(); return value as i32; }\n",
    )
    .unwrap();
    let third = server.request(3, &main);
    assert!(third.contains("\"success\": true"), "{third}");

    fs::write(&leaf, "export fn answer(): string { return \"no\"; }\n").unwrap();
    let fourth = server.request(4, &main);
    assert!(fourth.contains("\"success\": false"), "{fourth}");
    assert!(
        fourth.contains("expected `u32`, found `string`"),
        "{fourth}"
    );

    let malformed = server.send_raw("check 5 zz");
    assert!(malformed.contains("\"success\": false"), "{malformed}");
    assert!(malformed.contains("non-hex"), "{malformed}");

    let style = directory.join("style.xts");
    fs::write(&style, "fn style(): i32 {\n   return 1;\n}\n").unwrap();
    let lint = server.request_mode("lint", 6, &style);
    assert_eq!(lint, one_shot_lint(&style));
    assert!(lint.contains("lint/indentation"), "{lint}");

    let recovered = server.request(7, &main);
    assert!(recovered.contains("\"success\": false"), "{recovered}");

    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn check_server_invalidates_cached_hint_positions_when_source_moves() {
    let directory = temporary_directory("hint-shift");
    let source = directory.join("main.xts");
    let original = concat!(
        "fn main(): i32 {\n",
        "  let value = \"inferred\";\n",
        "  return 0;\n",
        "}\n",
    );
    fs::write(&source, original).unwrap();

    let mut server = Server::start();
    let first = server.request(1, &source);
    assert_eq!(first, one_shot(&source));
    assert!(first.contains("\"line\": 2"), "{first}");

    fs::write(&source, format!("// move by one line\n{original}")).unwrap();
    let second = server.request(2, &source);
    assert_eq!(second, one_shot(&source));
    assert!(second.contains("\"line\": 3"), "{second}");

    fs::remove_dir_all(directory).unwrap();
}
