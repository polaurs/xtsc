use std::fmt;
use std::path::{Path, PathBuf};

#[derive(Clone, Copy, Debug, Default, Eq, PartialEq)]
pub struct Span {
    pub source_id: usize,
    pub start: usize,
    pub end: usize,
    pub line: usize,
    pub column: usize,
}

impl Span {
    pub fn join(self, other: Span) -> Span {
        Span {
            source_id: self.source_id,
            start: self.start.min(other.start),
            end: self.end.max(other.end),
            line: self.line,
            column: self.column,
        }
    }
}

#[derive(Clone, Debug)]
pub struct SourceFile {
    pub path: PathBuf,
    pub text: String,
}

impl SourceFile {
    pub fn display_path(&self) -> String {
        self.path.to_string_lossy().into_owned()
    }
}

pub fn span_end_position(source: &SourceFile, span: Span) -> (usize, usize) {
    let end = span.end.min(source.text.len());
    let prefix = &source.text[..end];
    let line = prefix.bytes().filter(|byte| *byte == b'\n').count() + 1;
    let line_start = prefix.rfind('\n').map_or(0, |index| index + 1);
    let column = source.text[line_start..end].chars().count() + 1;
    (line, column)
}

#[derive(Clone, Debug)]
pub struct Diagnostic {
    pub span: Option<Span>,
    pub code: Option<&'static str>,
    pub message: String,
}

impl Diagnostic {
    pub fn new(span: Span, message: impl Into<String>) -> Self {
        Self {
            span: Some(span),
            code: None,
            message: message.into(),
        }
    }

    pub fn global(message: impl Into<String>) -> Self {
        Self {
            span: None,
            code: None,
            message: message.into(),
        }
    }

    pub fn with_code(mut self, code: &'static str) -> Self {
        self.code = Some(code);
        self
    }
}

#[derive(Debug)]
pub struct CompileError {
    pub diagnostics: Vec<Diagnostic>,
}

impl CompileError {
    pub fn one(diagnostic: Diagnostic) -> Self {
        Self {
            diagnostics: vec![diagnostic],
        }
    }

    pub fn many(diagnostics: Vec<Diagnostic>) -> Self {
        Self { diagnostics }
    }

    pub fn render(&self, sources: &[SourceFile]) -> String {
        let mut output = String::new();
        for diagnostic in &self.diagnostics {
            if let Some(span) = diagnostic.span {
                let path = sources
                    .get(span.source_id)
                    .map(SourceFile::display_path)
                    .unwrap_or_else(|| "<unknown>".to_owned());
                output.push_str(&format!(
                    "{}:{}:{}: error: {}\n",
                    path, span.line, span.column, diagnostic.message
                ));
                if let Some(source) = sources.get(span.source_id) {
                    render_source_line(&mut output, source, span);
                }
            } else {
                output.push_str(&format!("error: {}\n", diagnostic.message));
            }
        }
        output
    }
}

impl fmt::Display for CompileError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        for (index, diagnostic) in self.diagnostics.iter().enumerate() {
            if index > 0 {
                writeln!(f)?;
            }
            write!(f, "error: {}", diagnostic.message)?;
        }
        Ok(())
    }
}

impl std::error::Error for CompileError {}

fn render_source_line(output: &mut String, source: &SourceFile, span: Span) {
    let Some(line) = source.text.lines().nth(span.line.saturating_sub(1)) else {
        return;
    };
    output.push_str(&format!("  {line}\n  "));
    let prefix_width = line
        .chars()
        .take(span.column.saturating_sub(1))
        .map(|character| if character == '\t' { 4 } else { 1 })
        .sum::<usize>();
    output.push_str(&" ".repeat(prefix_width));
    let width = source.text[span.start..span.end.min(source.text.len())]
        .chars()
        .count()
        .max(1);
    output.push_str(&"^".repeat(width));
    output.push('\n');
}

pub fn display_relative(path: &Path, root: &Path) -> String {
    path.strip_prefix(root)
        .unwrap_or(path)
        .to_string_lossy()
        .into_owned()
}
