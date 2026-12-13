use std::collections::BTreeMap;
use std::path::Path;

use crate::ast::{FunctionDecl, Item, TypeArg, TypeRef};
use crate::lex_protocol::json_string;
use crate::lexer::{Token, TokenKind, lex, lex_for_completion};
use crate::loader::{read_module_source, resolve_import};
use crate::parser::{STD_NAMESPACES, namespace_module, parse};

#[derive(Default)]
struct Members {
    namespaces: Vec<&'static str>,
    functions: BTreeMap<String, Vec<String>>,
}

pub fn render(input: &Path, source: &str, cursor: usize) -> String {
    let members = namespace_members(input, source, cursor).unwrap_or_default();
    let namespaces = members
        .namespaces
        .iter()
        .map(|name| format!(r#"{{"name":"{name}","kind":"module","signatures":["std.{name}"]}}"#));
    let functions = members.functions.iter().map(|(name, signatures)| {
        let signatures = signatures
            .iter()
            .map(|s| json_string(s))
            .collect::<Vec<_>>()
            .join(",");
        format!(
            r#"{{"name":{},"signatures":[{signatures}]}}"#,
            json_string(name)
        )
    });
    let items = namespaces.chain(functions).collect::<Vec<_>>().join(",");
    format!("{{\"version\":1,\"items\":[{items}]}}")
}

fn namespace_members(input: &Path, source: &str, cursor: usize) -> Option<Members> {
    let tokens = lex_for_completion(source);
    let (root, receiver, prefix) = member_at_cursor(&tokens, source, cursor)?;
    let module = if let Some(root) = root {
        if namespace_module(&tokens, root)? != "std" || !STD_NAMESPACES.contains(&receiver) {
            return None;
        }
        receiver.to_owned()
    } else {
        namespace_module(&tokens, receiver)?
    };
    let importer = input.canonicalize().unwrap_or_else(|_| input.to_owned());
    let target = resolve_import(&importer, &module)?;
    let source = read_module_source(&target).ok()?;
    let mut members = Members::default();
    if module == "std" {
        members.namespaces.extend(
            STD_NAMESPACES
                .into_iter()
                .filter(|name| name.starts_with(prefix)),
        );
    }
    for item in parse(lex(0, &source).ok()?).ok()?.items {
        if let Item::Function(function) = item
            && function.exported
            && !(module == "os" && function.external && function.link_name.is_none())
            && function.name.starts_with(prefix)
        {
            let signature = function_signature(&function);
            members
                .functions
                .entry(function.name)
                .or_default()
                .push(signature);
        }
    }
    Some(members)
}

fn member_at_cursor<'a>(
    tokens: &'a [Token],
    source: &'a str,
    cursor: usize,
) -> Option<(Option<&'a str>, &'a str, &'a str)> {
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
    let root = match leading {
        [previous @ .., root, sep] if matches!(sep.kind, TokenKind::Dot) => {
            if matches!(previous.last().map(|t| &t.kind), Some(TokenKind::Dot)) {
                return None;
            }
            let TokenKind::Identifier(root) = &root.kind else {
                return None;
            };
            Some(root.as_str())
        }
        _ => None,
    };
    if !matches!(dot.kind, TokenKind::Dot)
        || !source
            .get(dot.span.end..prefix_start)?
            .chars()
            .all(char::is_whitespace)
    {
        return None;
    }
    Some((root, receiver, prefix))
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
