use crate::diagnostic::{Diagnostic, Span};

#[derive(Clone, Debug, PartialEq)]
pub enum TokenKind {
    Identifier(String),
    Number(f64),
    String(String),
    TemplateStart,
    TemplateText(String),
    TemplateExprStart,
    TemplateExprEnd,
    TemplateEnd,
    OpenBrace,
    CloseBrace,
    OpenParen,
    CloseParen,
    OpenBracket,
    CloseBracket,
    Semicolon,
    Comma,
    Colon,
    Dot,
    Assign,
    FatArrow,
    Plus,
    Minus,
    Star,
    Slash,
    Percent,
    Bang,
    Less,
    Greater,
    LessEqual,
    GreaterEqual,
    EqualEqual,
    BangEqual,
    StrictEqual,
    StrictNotEqual,
    LogicalAnd,
    LogicalOr,
    Ampersand,
    Caret,
    Tilde,
    Question,
    Pipe,
    At,
    PlusPlus,
    MinusMinus,
    Eof,
}

impl TokenKind {
    pub fn name(&self) -> &'static str {
        match self {
            Self::Identifier(_) => "Identifier",
            Self::Number(_) => "Number",
            Self::String(_) => "String",
            Self::TemplateStart => "TemplateStart",
            Self::TemplateText(_) => "TemplateText",
            Self::TemplateExprStart => "TemplateExprStart",
            Self::TemplateExprEnd => "TemplateExprEnd",
            Self::TemplateEnd => "TemplateEnd",
            Self::OpenBrace => "OpenBrace",
            Self::CloseBrace => "CloseBrace",
            Self::OpenParen => "OpenParen",
            Self::CloseParen => "CloseParen",
            Self::OpenBracket => "OpenBracket",
            Self::CloseBracket => "CloseBracket",
            Self::Semicolon => "Semicolon",
            Self::Comma => "Comma",
            Self::Colon => "Colon",
            Self::Dot => "Dot",
            Self::Assign => "Assign",
            Self::FatArrow => "FatArrow",
            Self::Plus => "Plus",
            Self::Minus => "Minus",
            Self::Star => "Star",
            Self::Slash => "Slash",
            Self::Percent => "Percent",
            Self::Bang => "Bang",
            Self::Less => "Less",
            Self::Greater => "Greater",
            Self::LessEqual => "LessEqual",
            Self::GreaterEqual => "GreaterEqual",
            Self::EqualEqual => "EqualEqual",
            Self::BangEqual => "BangEqual",
            Self::StrictEqual => "StrictEqual",
            Self::StrictNotEqual => "StrictNotEqual",
            Self::LogicalAnd => "LogicalAnd",
            Self::LogicalOr => "LogicalOr",
            Self::Ampersand => "Ampersand",
            Self::Caret => "Caret",
            Self::Tilde => "Tilde",
            Self::Question => "Question",
            Self::Pipe => "Pipe",
            Self::At => "At",
            Self::PlusPlus => "PlusPlus",
            Self::MinusMinus => "MinusMinus",
            Self::Eof => "Eof",
        }
    }
}

#[derive(Clone, Debug)]
pub struct Token {
    pub kind: TokenKind,
    pub span: Span,
}

pub fn lex(source_id: usize, text: &str) -> Result<Vec<Token>, Diagnostic> {
    Lexer::new(source_id, text).run()
}

pub(crate) fn lex_for_completion(text: &str) -> Vec<Token> {
    let mut lexer = Lexer::new(0, text);
    // Keep the tokens preceding an incomplete string or other lexical error.
    let _ = lexer.scan();
    lexer.finish()
}

struct Lexer<'a> {
    source_id: usize,
    text: &'a str,
    bytes: &'a [u8],
    offset: usize,
    line: usize,
    column: usize,
    tokens: Vec<Token>,
    templates: Vec<TemplateMode>,
}

enum TemplateMode {
    Text(Span),
    Expression { opening: Span, braces: usize },
}

impl<'a> Lexer<'a> {
    fn new(source_id: usize, text: &'a str) -> Self {
        Self {
            source_id,
            text,
            bytes: text.as_bytes(),
            offset: 0,
            line: 1,
            column: 1,
            tokens: Vec::new(),
            templates: Vec::new(),
        }
    }

    fn run(mut self) -> Result<Vec<Token>, Diagnostic> {
        self.scan()?;
        if let Some(mode) = self.templates.last() {
            let (span, message) = match mode {
                TemplateMode::Text(opening) => (*opening, "unterminated template literal"),
                TemplateMode::Expression { opening, .. } => {
                    (*opening, "unterminated template interpolation")
                }
            };
            return Err(Diagnostic::new(span, message));
        }
        Ok(self.finish())
    }

    fn scan(&mut self) -> Result<(), Diagnostic> {
        while self.offset < self.bytes.len() {
            if let Some(TemplateMode::Text(opening)) = self.templates.last() {
                self.lex_template_text(*opening)?;
                continue;
            }
            let current = self.bytes[self.offset];
            if current.is_ascii_whitespace() {
                self.advance_char();
                continue;
            }
            if current == b'/' && self.peek_byte(1) == Some(b'/') {
                self.skip_line_comment();
                continue;
            }
            if current == b'/' && self.peek_byte(1) == Some(b'*') {
                self.skip_block_comment()?;
                continue;
            }
            let start = self.span_start();
            if current == b'`' {
                // Each open ancestor contributes its text mode and interpolation mode.
                if self.templates.len() >= 256 {
                    return Err(Diagnostic::new(
                        start,
                        "template nesting exceeds 128 levels",
                    ));
                }
                self.advance_char();
                self.push(TokenKind::TemplateStart, start);
                self.templates.push(TemplateMode::Text(start));
                continue;
            }
            if let Some(TemplateMode::Expression { braces, .. }) = self.templates.last_mut() {
                match current {
                    b'{' => *braces += 1,
                    b'}' if *braces == 0 => {
                        self.templates.pop();
                        self.advance_char();
                        self.push(TokenKind::TemplateExprEnd, start);
                        continue;
                    }
                    b'}' => *braces -= 1,
                    _ => {}
                }
            }
            if is_identifier_start(current) {
                self.lex_identifier(start);
                continue;
            }
            if current.is_ascii_digit() {
                self.lex_number(start)?;
                continue;
            }
            if current == b'"' || current == b'\'' {
                self.lex_string(start, current)?;
                continue;
            }
            self.lex_punctuation(start)?;
        }
        Ok(())
    }

    fn finish(mut self) -> Vec<Token> {
        self.tokens.push(Token {
            kind: TokenKind::Eof,
            span: self.current_span(),
        });
        self.tokens
    }

    fn lex_identifier(&mut self, start: Span) {
        let begin = self.offset;
        while let Some(current) = self.bytes.get(self.offset) {
            if !is_identifier_continue(*current) {
                break;
            }
            self.advance_char();
        }
        let text = &self.text[begin..self.offset];
        self.push(TokenKind::Identifier(text.to_owned()), start);
    }

    fn lex_number(&mut self, start: Span) -> Result<(), Diagnostic> {
        let begin = self.offset;
        let mut saw_dot = false;
        let mut saw_exponent = false;
        while let Some(current) = self.bytes.get(self.offset).copied() {
            if current.is_ascii_digit() || current == b'_' {
                self.advance_char();
                continue;
            }
            if current == b'.' && !saw_dot && !saw_exponent {
                saw_dot = true;
                self.advance_char();
                continue;
            }
            if (current == b'e' || current == b'E') && !saw_exponent {
                saw_exponent = true;
                self.advance_char();
                if matches!(self.bytes.get(self.offset), Some(b'+' | b'-')) {
                    self.advance_char();
                }
                continue;
            }
            break;
        }
        let raw = self.text[begin..self.offset].replace('_', "");
        let value = raw
            .parse::<f64>()
            .map_err(|_| Diagnostic::new(start, format!("invalid numeric literal `{raw}`")))?;
        self.push(TokenKind::Number(value), start);
        Ok(())
    }

    fn lex_string(&mut self, start: Span, quote: u8) -> Result<(), Diagnostic> {
        self.advance_char();
        let mut value = String::new();
        loop {
            let Some(current) = self.bytes.get(self.offset).copied() else {
                return Err(Diagnostic::new(start, "unterminated string literal"));
            };
            if current == quote {
                self.advance_char();
                self.push(TokenKind::String(value), start);
                return Ok(());
            }
            if current == b'\n' || current == b'\r' {
                return Err(Diagnostic::new(start, "unterminated string literal"));
            }
            if current != b'\\' {
                let character = self.text[self.offset..].chars().next().unwrap();
                value.push(character);
                self.advance_char();
                continue;
            }
            value.extend(self.lex_escape(start, false)?);
        }
    }

    fn lex_template_text(&mut self, opening: Span) -> Result<(), Diagnostic> {
        let start = self.span_start();
        let mut value = String::new();
        while let Some(current) = self.peek_byte(0) {
            let interpolation = current == b'$' && self.peek_byte(1) == Some(b'{');
            if current == b'`' || interpolation {
                if self.offset > start.start {
                    self.push(TokenKind::TemplateText(value), start);
                }
                let delimiter = self.span_start();
                self.advance_char();
                if interpolation {
                    self.advance_char();
                    self.push(TokenKind::TemplateExprStart, delimiter);
                    self.templates.push(TemplateMode::Expression {
                        opening: delimiter,
                        braces: 0,
                    });
                } else {
                    self.push(TokenKind::TemplateEnd, delimiter);
                    self.templates.pop();
                }
                return Ok(());
            }
            match current {
                b'\\' => value.extend(self.lex_escape(opening, true)?),
                b'\r' => {
                    self.advance_char();
                    if self.peek_byte(0) == Some(b'\n') {
                        self.advance_char();
                    }
                    value.push('\n');
                }
                _ => {
                    value.push(self.text[self.offset..].chars().next().unwrap());
                    self.advance_char();
                }
            }
        }
        Err(Diagnostic::new(opening, "unterminated template literal"))
    }

    fn lex_escape(&mut self, start: Span, template: bool) -> Result<Option<char>, Diagnostic> {
        self.advance_char();
        let Some(escaped) = self.peek_byte(0) else {
            return Err(Diagnostic::new(start, "unterminated escape sequence"));
        };
        let character = match escaped {
            b'n' => '\n',
            b'r' => '\r',
            b't' => '\t',
            b'0' => '\0',
            b'\\' => '\\',
            b'"' => '"',
            b'\'' => '\'',
            b'`' | b'$' if template => escaped as char,
            b'\n' | b'\r' if template => {
                self.advance_char();
                if escaped == b'\r' && self.peek_byte(0) == Some(b'\n') {
                    self.advance_char();
                }
                return Ok(None);
            }
            other => {
                return Err(Diagnostic::new(
                    self.current_span(),
                    format!("unsupported escape sequence `\\{}`", other as char),
                ));
            }
        };
        self.advance_char();
        Ok(Some(character))
    }

    fn lex_punctuation(&mut self, start: Span) -> Result<(), Diagnostic> {
        let current = self.bytes[self.offset];
        let next = self.peek_byte(1);
        let next_next = self.peek_byte(2);
        let (kind, width) = match (current, next, next_next) {
            (b'=', Some(b'='), Some(b'=')) => (TokenKind::StrictEqual, 3),
            (b'!', Some(b'='), Some(b'=')) => (TokenKind::StrictNotEqual, 3),
            (b'=', Some(b'>'), _) => (TokenKind::FatArrow, 2),
            (b'=', Some(b'='), _) => (TokenKind::EqualEqual, 2),
            (b'!', Some(b'='), _) => (TokenKind::BangEqual, 2),
            (b'<', Some(b'='), _) => (TokenKind::LessEqual, 2),
            (b'>', Some(b'='), _) => (TokenKind::GreaterEqual, 2),
            (b'&', Some(b'&'), _) => (TokenKind::LogicalAnd, 2),
            (b'|', Some(b'|'), _) => (TokenKind::LogicalOr, 2),
            (b'&', _, _) => (TokenKind::Ampersand, 1),
            (b'^', _, _) => (TokenKind::Caret, 1),
            (b'~', _, _) => (TokenKind::Tilde, 1),
            (b'?', _, _) => (TokenKind::Question, 1),
            (b'|', _, _) => (TokenKind::Pipe, 1),
            (b'@', _, _) => (TokenKind::At, 1),
            (b'+', Some(b'+'), _) => (TokenKind::PlusPlus, 2),
            (b'-', Some(b'-'), _) => (TokenKind::MinusMinus, 2),
            (b'{', _, _) => (TokenKind::OpenBrace, 1),
            (b'}', _, _) => (TokenKind::CloseBrace, 1),
            (b'(', _, _) => (TokenKind::OpenParen, 1),
            (b')', _, _) => (TokenKind::CloseParen, 1),
            (b'[', _, _) => (TokenKind::OpenBracket, 1),
            (b']', _, _) => (TokenKind::CloseBracket, 1),
            (b';', _, _) => (TokenKind::Semicolon, 1),
            (b',', _, _) => (TokenKind::Comma, 1),
            (b':', _, _) => (TokenKind::Colon, 1),
            (b'.', _, _) => (TokenKind::Dot, 1),
            (b'=', _, _) => (TokenKind::Assign, 1),
            (b'+', _, _) => (TokenKind::Plus, 1),
            (b'-', _, _) => (TokenKind::Minus, 1),
            (b'*', _, _) => (TokenKind::Star, 1),
            (b'/', _, _) => (TokenKind::Slash, 1),
            (b'%', _, _) => (TokenKind::Percent, 1),
            (b'!', _, _) => (TokenKind::Bang, 1),
            (b'<', _, _) => (TokenKind::Less, 1),
            (b'>', _, _) => (TokenKind::Greater, 1),
            _ => {
                return Err(Diagnostic::new(
                    start,
                    format!("unexpected character `{}`", current as char),
                ));
            }
        };
        for _ in 0..width {
            self.advance_char();
        }
        self.push(kind, start);
        Ok(())
    }

    fn skip_line_comment(&mut self) {
        while let Some(current) = self.bytes.get(self.offset) {
            if *current == b'\n' {
                break;
            }
            self.advance_char();
        }
    }

    fn skip_block_comment(&mut self) -> Result<(), Diagnostic> {
        let start = self.current_span();
        self.advance_char();
        self.advance_char();
        loop {
            match (self.bytes.get(self.offset), self.bytes.get(self.offset + 1)) {
                (Some(b'*'), Some(b'/')) => {
                    self.advance_char();
                    self.advance_char();
                    return Ok(());
                }
                (Some(_), _) => self.advance_char(),
                (None, _) => return Err(Diagnostic::new(start, "unterminated block comment")),
            }
        }
    }

    fn advance_char(&mut self) {
        let character = self.text[self.offset..].chars().next().unwrap();
        self.offset += character.len_utf8();
        if character == '\n' {
            self.line += 1;
            self.column = 1;
        } else {
            self.column += 1;
        }
    }

    fn peek_byte(&self, distance: usize) -> Option<u8> {
        self.bytes.get(self.offset + distance).copied()
    }

    fn span_start(&self) -> Span {
        Span {
            source_id: self.source_id,
            start: self.offset,
            end: self.offset,
            line: self.line,
            column: self.column,
        }
    }

    fn current_span(&self) -> Span {
        Span {
            source_id: self.source_id,
            start: self.offset,
            end: self.offset,
            line: self.line,
            column: self.column,
        }
    }

    fn push(&mut self, kind: TokenKind, start: Span) {
        self.tokens.push(Token {
            kind,
            span: Span {
                source_id: self.source_id,
                start: start.start,
                end: self.offset,
                line: start.line,
                column: start.column,
            },
        });
    }
}

fn is_identifier_start(byte: u8) -> bool {
    byte.is_ascii_alphabetic() || byte == b'_' || byte == b'$'
}

fn is_identifier_continue(byte: u8) -> bool {
    is_identifier_start(byte) || byte.is_ascii_digit()
}

#[cfg(test)]
mod tests {
    use super::{TokenKind, lex};

    #[test]
    fn lexes_function_and_comments() {
        let tokens = lex(
            0,
            "// heading\nfn add(a: u32, b: u32): u32 { return a + b; }",
        )
        .unwrap();
        assert!(matches!(
            &tokens[0].kind,
            TokenKind::Identifier(value) if value == "fn"
        ));
        assert!(matches!(tokens.last().unwrap().kind, TokenKind::Eof));
    }

    #[test]
    fn reports_unterminated_string() {
        let error = lex(0, "\"hello").unwrap_err();
        assert!(error.message.contains("unterminated"));
    }
}
