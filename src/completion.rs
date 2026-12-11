use std::collections::BTreeMap;
use std::path::Path;

use crate::ast::{FunctionDecl, Item, TypeArg, TypeRef};
use crate::lex_protocol::json_string;
use crate::lexer::{Token, TokenKind, lex, lex_for_completion};
use crate::loader::{read_module_source, resolve_import};
use crate::parser::{namespace_module, parse};

pub fn render(input: &Path, source: &str, cursor: usize) -> String {
    let items = namespace_members(input, source, cursor).unwrap_or_default();
    let items = items
        .iter()
        .map(|(name, signatures)| {
            let signatures = signatures
                .iter()
                .map(|signature| json_string(signature))
                .collect::<Vec<_>>()
                .join(",");
            format!(
                "{{\"name\":{},\"signatures\":[{signatures}]}}",
                json_string(name)
            )
        })
        .collect::<Vec<_>>()
        .join(",");
    format!("{{\"version\":1,\"items\":[{items}]}}")
}

fn namespace_members(
    input: &Path,
    source: &str,
    cursor: usize,
) -> Option<BTreeMap<String, Vec<String>>> {
    let tokens = lex_for_completion(source);
    let (receiver, prefix) = member_at_cursor(&tokens, source, cursor)?;
    let module = namespace_module(&tokens, receiver)?;
    let importer = input.canonicalize().unwrap_or_else(|_| input.to_owned());
    let target = resolve_import(&importer, &module)?;
    let source = read_module_source(&target).ok()?;
    let module = parse(lex(0, &source).ok()?).ok()?;
    let mut members = BTreeMap::<String, Vec<String>>::new();
    for item in module.items {
        if let Item::Function(function) = item
            && function.exported
            && function.name.starts_with(prefix)
        {
            let signature = function_signature(&function);
            members.entry(function.name).or_default().push(signature);
        }
    }
    Some(members)
}

fn member_at_cursor<'a>(
    tokens: &'a [Token],
    source: &'a str,
    cursor: usize,
) -> Option<(&'a str, &'a str)> {
    let before = tokens.partition_point(|token| token.span.start < cursor);
    let (tokens, prefix, prefix_start) = match tokens.get(..before)?.split_last()? {
        (
            Token {
                kind: TokenKind::Identifier(_),
                span,
            },
            rest,
        ) if cursor <= span.end => (rest, source.get(span.start..cursor)?, span.start),
        _ => (&tokens[..before], "", cursor),
    };
    let [leading @ .., receiver, dot] = tokens else {
        return None;
    };
    let TokenKind::Identifier(receiver) = &receiver.kind else {
        return None;
    };
    if !matches!(dot.kind, TokenKind::Dot)
        || matches!(
            leading.last().map(|token| &token.kind),
            Some(TokenKind::Dot)
        )
        || !source
            .get(dot.span.end..prefix_start)?
            .chars()
            .all(char::is_whitespace)
    {
        return None;
    }
    Some((receiver, prefix))
}

fn function_signature(function: &FunctionDecl) -> String {
    let params = function
        .params
        .iter()
        .map(|param| format!("{}: {}", param.name, display_type(&param.ty)))
        .collect::<Vec<_>>()
        .join(", ");
    format!(
        "{}({params}): {}",
        function.name,
        display_type(&function.return_type)
    )
}

fn display_type(ty: &TypeRef) -> String {
    if ty.args.is_empty() {
        return ty.name.clone();
    }
    let args = ty
        .args
        .iter()
        .map(|arg| match arg {
            TypeArg::Type(ty) => display_type(ty),
            TypeArg::Const(value) => value.to_string(),
        })
        .collect::<Vec<_>>()
        .join(", ");
    format!("{}<{args}>", ty.name)
}
