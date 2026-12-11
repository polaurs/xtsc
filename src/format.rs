use crate::diagnostic::{Diagnostic, Span};
use crate::lexer::{self, Token, TokenKind};
use crate::parser;
use std::fs::{self, OpenOptions};
use std::io::{self, Write};
use std::ops::Range;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{SystemTime, UNIX_EPOCH};

const INDENT: &str = "  ";
static NEXT_TEMP: AtomicU64 = AtomicU64::new(0);

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct LintIssue {
    pub span: Span,
    pub code: &'static str,
    pub message: String,
}

#[derive(Clone, Debug)]
struct SourceLine {
    offset: usize,
    body: String,
    protected: bool,
    expected_indent: usize,
    blank: bool,
    spacing_edits: Vec<SpacingEdit>,
}

#[derive(Clone, Debug, PartialEq, Eq)]
enum Spacing {
    OperatorSpace,
    PunctuationSpace,
    PunctuationTight,
}

#[derive(Clone, Debug)]
struct SpacingEdit {
    gap: Range<usize>,
    spacing: Spacing,
}

/// Formats an XTS module without moving tokens between lines.
///
/// Canonicalizes block indentation, line trivia and inline spacing.
pub fn format_source(text: &str) -> Result<String, Diagnostic> {
    let layout = layout_lines(text)?;
    let mut output = Vec::<String>::new();
    let mut pending_blank = false;

    for line in layout {
        if line.blank && !line.protected {
            if !output.is_empty() {
                pending_blank = true;
            }
            continue;
        }

        if pending_blank {
            output.push(String::new());
            pending_blank = false;
        }

        if line.protected {
            output.push(line.body);
        } else {
            let mut formatted = INDENT.repeat(line.expected_indent);
            let mut start = line.body.len() - line.body.trim_start_matches([' ', '\t']).len();
            let end = line.body.trim_end_matches([' ', '\t']).len();
            for edit in line.spacing_edits {
                formatted.push_str(&line.body[start..edit.gap.start]);
                if edit.spacing != Spacing::PunctuationTight {
                    formatted.push(' ');
                }
                start = edit.gap.end;
            }
            formatted.push_str(&line.body[start..end]);
            output.push(formatted);
        }
    }

    if output.is_empty() {
        return Ok(String::new());
    }
    Ok(output.join("\n") + "\n")
}

pub fn lint_source(text: &str) -> Result<Vec<LintIssue>, Diagnostic> {
    if text.is_empty() {
        return Ok(Vec::new());
    }

    let layout = layout_lines(text)?;
    let mut issues = Vec::new();
    let mut seen_content = false;
    let mut after_blank = false;
    let last_content = layout.iter().rposition(|line| !line.blank);

    if let Some(line_ending) = text.find("\r\n") {
        issues.push(LintIssue {
            span: span_for_range(text, line_ending, line_ending + 1),
            code: "lint/line-ending",
            message: "use LF line endings".to_owned(),
        });
    }

    for (index, line) in layout.iter().enumerate() {
        if line.blank && !line.protected {
            if !seen_content
                || after_blank
                || last_content.is_some_and(|last_content| index > last_content)
            {
                issues.push(issue_for_line(
                    text,
                    line.offset,
                    line,
                    "lint/blank-line",
                    "remove redundant blank line",
                ));
            }
            after_blank = true;
            continue;
        }

        seen_content = true;
        after_blank = false;
        if !line.protected {
            let leading = line.body.len() - line.body.trim_start_matches([' ', '\t']).len();
            let trailing_start = line.body.trim_end_matches([' ', '\t']).len();
            if line.body[..leading] != INDENT.repeat(line.expected_indent) {
                issues.push(issue_for_line(
                    text,
                    line.offset,
                    line,
                    "lint/indentation",
                    "use two spaces per block indentation level",
                ));
            }
            if line
                .spacing_edits
                .iter()
                .any(|edit| edit.spacing == Spacing::OperatorSpace)
            {
                issues.push(issue_for_line(
                    text,
                    line.offset,
                    line,
                    "lint/operator-spacing",
                    "use one space on each side of inline operators",
                ));
            }
            if line
                .spacing_edits
                .iter()
                .any(|edit| edit.spacing != Spacing::OperatorSpace)
            {
                issues.push(issue_for_line(
                    text,
                    line.offset,
                    line,
                    "lint/punctuation-spacing",
                    "normalize inline punctuation spacing",
                ));
            }
            if trailing_start < line.body.len() {
                issues.push(issue_for_line(
                    text,
                    line.offset,
                    line,
                    "lint/trailing-whitespace",
                    "remove trailing whitespace",
                ));
            }
        }
    }

    if !text.is_empty() && !text.ends_with('\n') {
        let last = layout.last().expect("non-empty source has a line");
        let start = text.rfind('\n').map_or(0, |index| index + 1);
        let end = (start + last.body.len()).max(start + 1).min(text.len());
        issues.push(LintIssue {
            span: span_for_range(text, start, end),
            code: "lint/final-newline",
            message: "end the file with one newline".to_owned(),
        });
    }

    issues.sort_by_key(|issue| (issue.span.line, issue.span.column, issue.code));
    Ok(issues)
}

fn layout_lines(text: &str) -> Result<Vec<SourceLine>, Diagnostic> {
    let tokens = lexer::lex(0, text)?;
    let mut binary_gaps = vec![false; tokens.len()];
    parser::visit_binary_operators(&tokens, |start, end| {
        binary_gaps[start] = true;
        binary_gaps[end] = true;
    })?;
    let mut protected = vec![false; text.split('\n').count()];
    mark_protected_lines(text, &tokens, &mut protected);

    let mut depth_by_line = vec![0i32; protected.len()];
    let mut leading_close_count_by_line = vec![0usize; protected.len()];
    let mut seen_non_close_by_line = vec![false; protected.len()];
    for token in &tokens {
        if token.kind == TokenKind::Eof {
            continue;
        }
        let index = token.span.line.saturating_sub(1);
        if index >= depth_by_line.len() {
            continue;
        }
        if !seen_non_close_by_line[index] {
            if token.kind == TokenKind::CloseBrace {
                leading_close_count_by_line[index] += 1;
            } else {
                seen_non_close_by_line[index] = true;
            }
        }
        match token.kind {
            TokenKind::OpenBrace => depth_by_line[index] += 1,
            TokenKind::CloseBrace => depth_by_line[index] -= 1,
            _ => {}
        }
    }

    let mut depth = 0i32;
    let mut lines = Vec::new();
    let mut offset = 0;
    let parts = text.split('\n').collect::<Vec<_>>();
    for (index, raw_body) in parts.iter().enumerate() {
        let body = raw_body.strip_suffix('\r').unwrap_or(raw_body);
        let indent_depth = depth
            .saturating_sub(leading_close_count_by_line.get(index).copied().unwrap_or(0) as i32);
        let blank = body.trim().is_empty();
        lines.push(SourceLine {
            offset,
            body: body.to_owned(),
            protected: protected.get(index).copied().unwrap_or(false),
            expected_indent: usize::try_from(indent_depth).unwrap_or(0),
            blank,
            spacing_edits: Vec::new(),
        });
        depth += depth_by_line.get(index).copied().unwrap_or(0);
        if depth < 0 {
            return Err(Diagnostic::global(
                "formatter observed an unmatched closing brace",
            ));
        }
        offset += raw_body.len();
        if index + 1 < parts.len() {
            offset += 1;
        }
    }

    if text.ends_with('\n') && lines.last().is_some_and(|line| line.body.is_empty()) {
        lines.pop();
    }
    collect_spacing_edits(text, &tokens, &binary_gaps, &mut lines);
    Ok(lines)
}

fn punctuation_spacing(left: &TokenKind, right: &TokenKind) -> Option<Spacing> {
    use TokenKind::*;
    match (left, right) {
        (_, Comma | Colon | Question)
        | (OpenBrace, CloseBrace)
        | (Comma, CloseParen | CloseBracket) => Some(Spacing::PunctuationTight),
        (CloseBrace, CloseBrace) => None,
        (OpenBrace | Comma | Colon | FatArrow, _)
        | (_, CloseBrace | FatArrow)
        | (Identifier(_) | CloseParen | Greater, OpenBrace) => Some(Spacing::PunctuationSpace),
        _ => None,
    }
}

fn collect_spacing_edits(
    text: &str,
    tokens: &[Token],
    binary_gaps: &[bool],
    lines: &mut [SourceLine],
) {
    for (index, pair) in tokens.windows(2).enumerate() {
        let left = &pair[0];
        let right = &pair[1];
        if right.kind == TokenKind::Eof {
            continue;
        }
        let line = &mut lines[right.span.line - 1];
        if line.protected {
            continue;
        }
        let spacing = if binary_gaps[index + 1]
            || left.kind == TokenKind::Assign
            || right.kind == TokenKind::Assign
        {
            Some(Spacing::OperatorSpace)
        } else {
            punctuation_spacing(&left.kind, &right.kind)
        };
        let Some(spacing) = spacing else { continue };
        let gap = &text[left.span.end..right.span.start];
        let expected = if spacing == Spacing::PunctuationTight {
            ""
        } else {
            " "
        };
        if gap != expected && gap.bytes().all(|byte| matches!(byte, b' ' | b'\t')) {
            line.spacing_edits.push(SpacingEdit {
                gap: (left.span.end - line.offset)..(right.span.start - line.offset),
                spacing,
            });
        }
    }
}

fn mark_protected_lines(text: &str, tokens: &[Token], protected: &mut [bool]) {
    for token in tokens {
        if matches!(token.kind, TokenKind::TemplateText(_)) {
            // Indenting the delimiter after a final LF would add to the template text.
            let end = token.span.end.saturating_add(1).min(text.len());
            mark_line_range(text, token.span.start, end, protected);
        }
    }

    let mut cursor = 0;
    for token in tokens {
        mark_block_comments(text, cursor, token.span.start, protected);
        cursor = cursor.max(token.span.end);
    }
    mark_block_comments(text, cursor, text.len(), protected);
}

fn mark_block_comments(text: &str, start: usize, end: usize, protected: &mut [bool]) {
    let mut cursor = start;
    while cursor < end {
        let segment = &text[cursor..end];
        let Some(relative) = segment.find("/*") else {
            break;
        };
        if segment
            .find("//")
            .is_some_and(|line_comment| line_comment < relative)
        {
            let Some(newline) = segment.find('\n') else {
                break;
            };
            cursor += newline + 1;
            continue;
        }

        let opening = cursor + relative;
        let close = text[opening + 2..end]
            .find("*/")
            .map_or(end, |relative| opening + 2 + relative + 2);
        mark_line_range(text, opening, close, protected);
        cursor = close;
    }
}

fn mark_line_range(text: &str, start: usize, end: usize, protected: &mut [bool]) {
    if protected.is_empty() {
        return;
    }
    let start_line = text.as_bytes()[..start.min(text.len())]
        .iter()
        .copied()
        .filter(|byte| *byte == b'\n')
        .count();
    let end_offset = end.saturating_sub(1).min(text.len());
    let end_line = text.as_bytes()[..end_offset]
        .iter()
        .copied()
        .filter(|byte| *byte == b'\n')
        .count();
    for line in start_line..=end_line.min(protected.len() - 1) {
        protected[line] = true;
    }
}

fn issue_for_line(
    text: &str,
    byte_offset: usize,
    line: &SourceLine,
    code: &'static str,
    message: &str,
) -> LintIssue {
    let leading = line.body.len() - line.body.trim_start_matches([' ', '\t']).len();
    let content_start = byte_offset + leading;
    let content_end = byte_offset + line.body.trim_end_matches([' ', '\t']).len();
    LintIssue {
        span: span_for_range(
            text,
            content_start,
            content_end.max(content_start + 1).min(text.len()),
        ),
        code,
        message: message.to_owned(),
    }
}

fn span_for_range(text: &str, start: usize, end: usize) -> Span {
    let start = start.min(text.len());
    let end = end.max(start + 1).min(text.len());
    let line = text[..start].bytes().filter(|byte| *byte == b'\n').count() + 1;
    let line_start = text[..start].rfind('\n').map_or(0, |index| index + 1);
    let column = text[line_start..start].chars().count() + 1;
    Span {
        source_id: 0,
        start,
        end,
        line,
        column,
    }
}

/// Replaces a formatted source through a same-directory temporary file.
///
/// The original permission bits are applied before the rename. A failed write,
/// flush or rename leaves the original directory entry unchanged.
pub fn write_source_atomically(path: &Path, text: &str) -> io::Result<()> {
    let metadata = fs::metadata(path)?;
    let permissions = metadata.permissions();
    OpenOptions::new().write(true).open(path)?;
    let parent = path.parent().unwrap_or_else(|| Path::new("."));
    let (temporary, mut file) = create_temporary_file(parent, &permissions)?;

    let result = (|| {
        file.write_all(text.as_bytes())?;
        file.sync_all()?;
        drop(file);
        fs::set_permissions(&temporary, permissions)?;
        fs::rename(&temporary, path)
    })();

    if result.is_err() {
        let _ = fs::remove_file(&temporary);
    }
    result
}

fn create_temporary_file(
    parent: &Path,
    permissions: &fs::Permissions,
) -> io::Result<(PathBuf, fs::File)> {
    for _ in 0..100 {
        let timestamp = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap_or_default()
            .as_nanos();
        let sequence = NEXT_TEMP.fetch_add(1, Ordering::Relaxed);
        let temporary = parent.join(format!(
            ".xtsc-fmt.{}.{timestamp}.{sequence}",
            std::process::id()
        ));
        let mut options = OpenOptions::new();
        options.write(true).create_new(true);
        #[cfg(unix)]
        {
            use std::os::unix::fs::{OpenOptionsExt, PermissionsExt};
            options.mode(permissions.mode() & 0o777);
        }
        match options.open(&temporary) {
            Ok(file) => {
                if let Err(error) = fs::set_permissions(&temporary, permissions.clone()) {
                    drop(file);
                    let _ = fs::remove_file(&temporary);
                    return Err(error);
                }
                return Ok((temporary, file));
            }
            Err(error) if error.kind() == io::ErrorKind::AlreadyExists => continue,
            Err(error) => return Err(error),
        }
    }
    Err(io::Error::new(
        io::ErrorKind::AlreadyExists,
        "cannot allocate a unique formatter temporary file",
    ))
}

#[cfg(test)]
mod tests {
    use super::{format_source, lint_source};

    #[test]
    fn formats_indentation_and_line_trivia_idempotently() {
        let source = concat!(
            "\n\n",
            "fn main(): i32 {\r\n",
            "\tif (true) {  \r\n",
            "        const text = `keep  \n",
            "  this`;   \r\n",
            "    }\r\n",
            "\r\n",
            "\r\n",
            "  return 0;\r\n",
            "}"
        );
        let expected = concat!(
            "fn main(): i32 {\n",
            "  if (true) {\n",
            "        const text = `keep  \n",
            "  this`;   \n",
            "  }\n",
            "\n",
            "  return 0;\n",
            "}\n"
        );
        let formatted = format_source(source).unwrap();
        assert_eq!(formatted, expected);
        assert_eq!(format_source(&formatted).unwrap(), formatted);
    }

    #[test]
    fn reports_only_style_issues_and_preserves_protected_content() {
        let source = "fn main(): i32 {  \n\treturn 0;\n}\n\n\n";
        let issues = lint_source(source).unwrap();
        assert!(issues.iter().any(|issue| issue.code == "lint/indentation"));
        assert!(
            issues
                .iter()
                .any(|issue| issue.code == "lint/trailing-whitespace")
        );
        assert!(issues.iter().any(|issue| issue.code == "lint/blank-line"));
        let formatted = format_source(source).unwrap();
        assert_eq!(formatted, "fn main(): i32 {\n  return 0;\n}\n");
        assert!(lint_source(&formatted).unwrap().is_empty());
    }

    #[test]
    fn keeps_nested_generics_and_string_contents() {
        let source = "type Nested = { pointer: Ptr<Ptr<u8>>; text: \" a  b \"; };\n";
        assert_eq!(format_source(source).unwrap(), source);
    }

    #[test]
    fn formats_continued_if_conditions_and_legacy_statement_bodies() {
        let source = concat!(
            "fn check(flag: boolean, value: u32): u32 {\n",
            "  if (flag)&&value==20 { return value; }\n",
            "  if (flag) -1;\n",
            "  if (flag) (value+1);\n",
            "  return 0;\n",
            "}\n",
        );
        let expected = concat!(
            "fn check(flag: boolean, value: u32): u32 {\n",
            "  if (flag) && value == 20 { return value; }\n",
            "  if (flag) -1;\n",
            "  if (flag) (value + 1);\n",
            "  return 0;\n",
            "}\n",
        );
        let formatted = format_source(source).unwrap();
        assert_eq!(formatted, expected);
        assert_eq!(format_source(&formatted).unwrap(), expected);
    }

    #[test]
    fn formats_binary_operators_and_assignments_without_splitting_shifts() {
        let source = concat!(
            "fn demo(left: u32, right: u32): u32 {\n",
            "  let value:u32=left<<2|right&3;\n",
            "  value\t= value  >>\tright;\n",
            "  if (left<right&&right!==0) { return value^~left; }\n",
            "  return value+right*2-1;\n",
            "}\n"
        );
        let expected = concat!(
            "fn demo(left: u32, right: u32): u32 {\n",
            "  let value: u32 = left << 2 | right & 3;\n",
            "  value = value >> right;\n",
            "  if (left < right && right !== 0) { return value ^ ~left; }\n",
            "  return value + right * 2 - 1;\n",
            "}\n"
        );
        let issues = lint_source(source).unwrap();
        assert_eq!(
            issues
                .iter()
                .map(|issue| (issue.span.line, issue.code))
                .collect::<Vec<_>>(),
            [
                (2, "lint/operator-spacing"),
                (2, "lint/punctuation-spacing"),
                (3, "lint/operator-spacing"),
                (4, "lint/operator-spacing"),
                (5, "lint/operator-spacing"),
            ]
        );
        assert_eq!(format_source(source).unwrap(), expected);
        assert_eq!(format_source(expected).unwrap(), expected);
        assert!(lint_source(expected).unwrap().is_empty());
    }

    #[test]
    fn preserves_generics_unary_operators_and_protected_lines() {
        let source = concat!(
            "type Nested= { pointer: Ptr<Ptr<u8>>; };\n",
            "fn main(): i32 {\n",
            "  let x = - 1;\n",
            "  unsafe(()=>{ x = - x; });\n",
            "  const quoted = \"a+b\";\n",
            "  const text=`keep ${x+1}`;\n",
            "  x=x/* keep */+1;\n",
            "  x = x+\n",
            "  2;\n",
            "  x = x  // keep\n",
            "  +3;\n",
            "  const interpolated = `${x+1}`;\n",
            "  return x;\n",
            "}\n"
        );
        let expected = concat!(
            "type Nested = { pointer: Ptr<Ptr<u8>>; };\n",
            "fn main(): i32 {\n",
            "  let x = - 1;\n",
            "  unsafe(() => { x = - x; });\n",
            "  const quoted = \"a+b\";\n",
            "  const text=`keep ${x+1}`;\n",
            "  x=x/* keep */+1;\n",
            "  x = x +\n",
            "  2;\n",
            "  x = x  // keep\n",
            "  + 3;\n",
            "  const interpolated = `${x + 1}`;\n",
            "  return x;\n",
            "}\n"
        );
        assert_eq!(format_source(source).unwrap(), expected);
        assert!(lint_source(expected).unwrap().is_empty());
    }

    #[test]
    fn sorts_one_operator_warning_with_other_warnings_on_the_line() {
        let source = "fn main(): i32 {\n    return 1+2*3;  \n}\n";
        let issues = lint_source(source).unwrap();
        let codes = issues.iter().map(|issue| issue.code).collect::<Vec<_>>();
        assert_eq!(
            codes,
            [
                "lint/indentation",
                "lint/operator-spacing",
                "lint/trailing-whitespace",
            ]
        );
        let spacing = &issues[1];
        assert_eq!(spacing.span, issues[0].span);
        assert_eq!(spacing.span, issues[2].span);
        assert_eq!(
            &source[spacing.span.start..spacing.span.end],
            "return 1+2*3;"
        );
        assert_eq!(
            spacing.message,
            "use one space on each side of inline operators"
        );
    }

    #[test]
    fn preserves_empty_lines_inside_templates_and_block_comments() {
        let source = concat!(
            "fn main(): i32 {\n",
            "  const text = `first\n",
            "\n",
            "third`;\n",
            "  /*\n",
            "\n",
            "  */\n",
            "  return 0;\n",
            "}\n"
        );
        assert_eq!(format_source(source).unwrap(), source);
        assert!(lint_source(source).unwrap().is_empty());
    }

    #[test]
    fn preserves_template_delimiters_at_the_start_of_a_line() {
        let source = concat!(
            "fn main(): i32 {\n",
            "  let boxed=`raw line\n",
            "${1+2}`;\n",
            "  const tail = `tail\n",
            "`;\n",
            "  return 0;\n",
            "}\n"
        );
        assert_eq!(format_source(source).unwrap(), source);
        assert!(lint_source(source).unwrap().is_empty());
    }

    #[test]
    fn moves_multiple_leading_closing_braces_to_the_outer_level() {
        let source = concat!(
            "fn main(): i32 {\n",
            "  if (true) {\n",
            "    {\n",
            "      return 0;\n",
            "        }}\n",
            "}\n"
        );
        let expected = concat!(
            "fn main(): i32 {\n",
            "  if (true) {\n",
            "    {\n",
            "      return 0;\n",
            "  }}\n",
            "}\n"
        );
        assert_eq!(format_source(source).unwrap(), expected);
    }

    #[test]
    fn keeps_empty_source_clean() {
        assert_eq!(format_source("").unwrap(), "");
        assert!(lint_source("").unwrap().is_empty());
    }

    #[test]
    fn ignores_block_comment_markers_inside_line_comments() {
        let source = concat!(
            "fn main(): i32 {\n",
            "        // prose with /* marker\n",
            "      /// docs with /* closed marker */\n",
            "        let value: u32 = 0;\n",
            "        return 0;\n",
            "}\n"
        );
        let expected = concat!(
            "fn main(): i32 {\n",
            "  // prose with /* marker\n",
            "  /// docs with /* closed marker */\n",
            "  let value: u32 = 0;\n",
            "  return 0;\n",
            "}\n"
        );

        assert!(
            lint_source(source)
                .unwrap()
                .iter()
                .any(|issue| issue.code == "lint/indentation")
        );
        assert_eq!(format_source(source).unwrap(), expected);
        assert!(lint_source(expected).unwrap().is_empty());
    }

    #[test]
    fn keeps_real_block_comments_after_line_comment_markers() {
        let source = concat!(
            "fn main(): i32 {\n",
            "  // prose with /* marker\n",
            "  /*\n",
            "        preserved\n",
            "  */\n",
            "  return 0;\n",
            "}\n"
        );

        assert_eq!(format_source(source).unwrap(), source);
        assert!(lint_source(source).unwrap().is_empty());
    }

    #[test]
    fn reports_crlf_line_endings_and_formats_to_lf() {
        let source = "fn main(): i32 {\r\n  return 0;\r\n}\r\n";
        let issues = lint_source(source).unwrap();

        assert!(issues.iter().any(|issue| issue.code == "lint/line-ending"));
        let formatted = format_source(source).unwrap();
        assert_eq!(formatted, "fn main(): i32 {\n  return 0;\n}\n");
        assert!(lint_source(&formatted).unwrap().is_empty());
    }

    #[test]
    fn classifies_mixed_leading_whitespace_as_indentation() {
        let source = "fn main(): i32 {\n\t return 0;\n}\n";
        let issues = lint_source(source).unwrap();

        assert!(issues.iter().any(|issue| issue.code == "lint/indentation"));
        assert!(
            !issues
                .iter()
                .any(|issue| issue.code == "lint/trailing-whitespace")
        );
    }

    #[test]
    fn preserves_templates_ending_in_multibyte_characters() {
        let source = "fn output(): string {\n  return `中文😀`;\n}\n";
        assert_eq!(format_source(source).unwrap(), source);
        assert!(lint_source(source).unwrap().is_empty());
    }
}
