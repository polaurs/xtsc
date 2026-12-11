use std::fmt::Write;

use crate::diagnostic::Diagnostic;
use crate::lexer::{Token, TokenKind};

pub fn json_string(value: &str) -> String {
    let mut output = String::from("\"");
    for character in value.chars() {
        match character {
            '"' => output.push_str("\\\""),
            '\\' => output.push_str("\\\\"),
            character if character.is_control() => {
                write!(&mut output, "\\u{:04x}", character as u32).unwrap();
            }
            character => output.push(character),
        }
    }
    output.push('"');
    output
}

pub fn render(result: Result<Vec<Token>, Diagnostic>) -> String {
    let success = result.is_ok();
    let mut output = format!("{{\"version\":1,\"success\":{success},\"tokens\":[");
    match result {
        Ok(tokens) => {
            for (index, token) in tokens.iter().enumerate() {
                if index != 0 {
                    output.push(',');
                }
                let kind = token.kind.name();
                let value = match &token.kind {
                    TokenKind::Identifier(value)
                    | TokenKind::String(value)
                    | TokenKind::TemplateText(value) => json_string(value),
                    TokenKind::Number(value) if value.is_infinite() => json_string("Infinity"),
                    TokenKind::Number(value) => format!("{value:.17e}"),
                    _ => "null".to_owned(),
                };
                let span = token.span;
                write!(&mut output, "{{\"kind\":{},\"value\":{value},\"start\":{},\"end\":{},\"line\":{},\"column\":{}}}", json_string(kind), span.start, span.end, span.line, span.column).unwrap();
            }
            output.push_str("],\"diagnostics\":[]}\n");
        }
        Err(diagnostic) => {
            let span = diagnostic.span.unwrap_or_default();
            writeln!(&mut output, "],\"diagnostics\":[{{\"start\":{},\"end\":{},\"line\":{},\"column\":{},\"message\":{}}}]}}", span.start, span.end, span.line, span.column, json_string(&diagnostic.message)).unwrap();
        }
    }
    output
}
