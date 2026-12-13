use crate::ast::{
    BinaryOp, Block, Expr, ExprKind, FunctionDecl, ImportBindings, ImportDecl, ImportName, Item,
    Module, Param, Stmt, StmtKind, SwitchArm, TagValue, TypeArg, TypeDecl, TypeDeclKind, TypeField,
    TypeFieldType, TypeRef, UnaryOp, VarDecl,
};
use crate::diagnostic::{Diagnostic, Span};
use crate::lexer::{Token, TokenKind};

// The Rust bootstrap implementation only carries these system modules.
pub(crate) const STD_NAMESPACES: [&str; 3] = ["fs", "os", "time"];

pub fn parse(tokens: Vec<Token>) -> Result<Module, Diagnostic> {
    Parser::new(&tokens, ignore_binary_operator).parse_module()
}

// Visit the half-open token range of each binary operator. A shift spans two tokens.
pub(crate) fn visit_binary_operators(
    tokens: &[Token],
    visit: impl FnMut(usize, usize),
) -> Result<(), Diagnostic> {
    Parser::new(tokens, visit).parse_module().map(|_| ())
}

fn ignore_binary_operator(_: usize, _: usize) {}

pub(crate) fn namespace_module(tokens: &[Token], namespace: &str) -> Option<String> {
    let mut parser = Parser::new(tokens, ignore_binary_operator);
    let mut depth = 0usize;
    while !parser.at_eof() {
        if depth == 0 && parser.at_word("import") {
            if let Ok(import) = parser.parse_import() {
                match import.bindings {
                    ImportBindings::Namespace(binding) if binding.name == namespace => {
                        return Some(import.module);
                    }
                    ImportBindings::Named(bindings)
                        if bindings.iter().any(|b| b.name == namespace) =>
                    {
                        return (import.module == "std" && STD_NAMESPACES.contains(&namespace))
                            .then(|| namespace.into());
                    }
                    _ => {}
                }
            }
            continue;
        }
        match parser.current().kind {
            TokenKind::OpenBrace | TokenKind::TemplateExprStart => depth += 1,
            TokenKind::CloseBrace | TokenKind::TemplateExprEnd => depth = depth.saturating_sub(1),
            _ => {}
        }
        parser.advance();
    }
    (namespace == "std").then(|| "std".into())
}

// Record only the qualified call sites that could need a synthetic import.
// Delay resolution until all imports (including aliases after a use) are known.
#[derive(Default)]
struct StandardUses {
    direct: Option<Span>,
    children: std::collections::BTreeMap<(String, String), Span>,
}

impl StandardUses {
    fn record(&mut self, callee: &Expr) {
        let ExprKind::Member { base, .. } = &callee.kind else {
            return;
        };
        match &base.kind {
            ExprKind::Ident(name) if name == "std" => self.direct = Some(base.span),
            ExprKind::Member {
                base: root, name, ..
            } if STD_NAMESPACES.contains(&name.as_str()) => {
                if let ExprKind::Ident(alias) = &root.kind {
                    self.children
                        .insert((alias.clone(), name.clone()), base.span);
                }
            }
            _ => {}
        }
    }

    fn resolve(self, items: &mut Vec<Item>) {
        if self.direct.is_none() && self.children.is_empty() {
            return;
        }
        let implicit = !items.iter().any(|item| match item {
            Item::Import(import) => import.bindings.names().iter().any(|n| n.name == "std"),
            Item::Function(f) => f.name == "std",
            Item::Type(t) => t.name == "std",
        });
        let namespace = |name, module, span| {
            Item::Import(ImportDecl {
                bindings: ImportBindings::Namespace(ImportName { name, span }),
                module,
                span,
                module_span: span,
                target: None,
            })
        };
        if implicit && let Some(span) = self.direct {
            items.push(namespace("std".into(), "std".into(), span));
        }
        for ((root, child), span) in self.children {
            if (root == "std" && implicit)
                || items.iter().any(|item| {
                    matches!(item, Item::Import(i) if i.module == "std"
                    && matches!(&i.bindings, ImportBindings::Namespace(n) if n.name == root))
                })
            {
                items.push(namespace(format!("{root}.{child}"), child, span));
            }
        }
    }
}

struct Parser<'a, Visit> {
    tokens: &'a [Token],
    position: usize,
    visit_binary_operator: Visit,
    standard: StandardUses,
}

impl<'a, Visit: FnMut(usize, usize)> Parser<'a, Visit> {
    fn new(tokens: &'a [Token], visit_binary_operator: Visit) -> Self {
        Self {
            tokens,
            position: 0,
            visit_binary_operator,
            standard: StandardUses::default(),
        }
    }

    fn parse_module(mut self) -> Result<Module, Diagnostic> {
        let source_id = self.tokens.first().map_or(0, |token| token.span.source_id);
        let mut items = Vec::new();
        while !self.at_eof() {
            if self.consume_punctuation(TokenKind::Semicolon) {
                continue;
            }
            if self.at_word("import") {
                let mut import = self.parse_import()?;
                if import.module == "std"
                    && let ImportBindings::Named(names) = &mut import.bindings
                {
                    let grouped = names
                        .extract_if(.., |n| STD_NAMESPACES.contains(&n.name.as_str()))
                        .collect::<Vec<_>>();
                    for name in &grouped {
                        items.push(Item::Import(ImportDecl {
                            bindings: ImportBindings::Namespace(name.clone()),
                            module: name.name.clone(),
                            module_span: name.span,
                            span: import.span,
                            target: None,
                        }));
                    }
                    if !grouped.is_empty() && names.is_empty() {
                        continue;
                    }
                }
                items.push(Item::Import(import));
                continue;
            }
            let exported = self.consume_word("export");
            if self.check_punctuation(&TokenKind::At) {
                return Err(self.error_here("decorators are not supported"));
            }
            if self.at_word("class") {
                return Err(self.error_here("class declarations are not supported"));
            }
            if self.at_word("type") {
                items.push(Item::Type(self.parse_type_declaration(exported)?));
                continue;
            }
            if self.at_word("declare") || self.at_word("fn") {
                let external = self.consume_word("declare");
                self.expect_word("fn")?;
                let start = self.previous().span;
                let name = self.expect_binding_name("function name")?;
                self.expect_punctuation(TokenKind::OpenParen, "`(`")?;
                let params = self.parse_parameters()?;
                items.push(Item::Function(
                    self.parse_function_body(start, name, params, exported, external)?,
                ));
                continue;
            }
            return Err(self.error_here("expected an import, type or `fn` declaration"));
        }
        self.standard.resolve(&mut items);
        Ok(Module { source_id, items })
    }

    fn parse_type_declaration(&mut self, exported: bool) -> Result<TypeDecl, Diagnostic> {
        let start = self.expect_word("type")?.span;
        let token = self.expect_binding_name("type name")?;
        let name = identifier_text(&token.kind).unwrap().to_owned();
        self.expect_punctuation(TokenKind::Assign, "`=`")?;
        let leading_pipe = self.consume_punctuation(TokenKind::Pipe);
        let first = self.parse_type_fields()?;
        let kind = if self.consume_punctuation(TokenKind::Pipe) {
            let mut variants = vec![first];
            loop {
                variants.push(self.parse_type_fields()?);
                if !self.consume_punctuation(TokenKind::Pipe) {
                    break;
                }
            }
            TypeDeclKind::Union(variants)
        } else if leading_pipe {
            return Err(self.error_here("a discriminated union requires at least two variants"));
        } else {
            TypeDeclKind::Record(first)
        };
        let end = self.previous().span;
        self.consume_punctuation(TokenKind::Semicolon);
        Ok(TypeDecl {
            name,
            kind,
            exported,
            span: start.join(end),
        })
    }

    fn parse_type_fields(&mut self) -> Result<Vec<TypeField>, Diagnostic> {
        self.expect_punctuation(TokenKind::OpenBrace, "`{`")?;
        let mut fields = Vec::new();
        while !self.check_punctuation(&TokenKind::CloseBrace) {
            let readonly = self.at_word("readonly")
                && self
                    .tokens
                    .get(self.position + 1)
                    .is_some_and(|token| matches!(token.kind, TokenKind::Identifier(_)));
            if readonly {
                self.advance();
            }
            let token = self.expect_identifier("field name")?;
            self.expect_punctuation(TokenKind::Colon, "`:`")?;
            let tag = match &self.current().kind {
                TokenKind::String(tag) => Some(TagValue::String(tag.clone())),
                TokenKind::Identifier(word) if word == "true" || word == "false" => {
                    Some(TagValue::Bool(word == "true"))
                }
                _ => None,
            };
            let ty = match tag {
                Some(tag) => {
                    self.advance();
                    TypeFieldType::Tag(tag)
                }
                None => TypeFieldType::Named(self.parse_type()?),
            };
            fields.push(TypeField {
                name: identifier_text(&token.kind).unwrap().to_owned(),
                ty,
                readonly,
                span: token.span,
            });
            if !self.consume_punctuation(TokenKind::Semicolon)
                && !self.consume_punctuation(TokenKind::Comma)
                && !self.check_punctuation(&TokenKind::CloseBrace)
            {
                return Err(self.error_here("expected `;`, `,` or `}` after a record field"));
            }
        }
        self.expect_punctuation(TokenKind::CloseBrace, "`}`")?;
        Ok(fields)
    }

    fn parse_import(&mut self) -> Result<ImportDecl, Diagnostic> {
        let start = self.expect_word("import")?.span;
        let bindings = if self.consume_punctuation(TokenKind::Star) {
            self.expect_word("as")?;
            let token = self.expect_binding_name("namespace name")?;
            ImportBindings::Namespace(ImportName {
                name: identifier_text(&token.kind).unwrap().to_owned(),
                span: token.span,
            })
        } else {
            self.expect_punctuation(TokenKind::OpenBrace, "`{` or `* as`")?;
            let mut names = Vec::new();
            if !self.check_punctuation(&TokenKind::CloseBrace) {
                loop {
                    let token = self.expect_binding_name("imported name")?;
                    names.push(ImportName {
                        name: identifier_text(&token.kind).unwrap().to_owned(),
                        span: token.span,
                    });
                    if !self.consume_punctuation(TokenKind::Comma) {
                        break;
                    }
                }
            }
            self.expect_punctuation(TokenKind::CloseBrace, "`}`")?;
            ImportBindings::Named(names)
        };
        self.expect_word("from")?;
        let module_token = self.expect_string("module path")?;
        let module = string_text(&module_token.kind).unwrap().to_owned();
        let module_span = module_token.span;
        let end = self.expect_semicolon()?;
        Ok(ImportDecl {
            bindings,
            module,
            module_span,
            span: start.join(end.span),
            target: None,
        })
    }

    fn parse_parameters(&mut self) -> Result<Vec<Param>, Diagnostic> {
        let mut params = Vec::new();
        if !self.check_punctuation(&TokenKind::CloseParen) {
            loop {
                let param_name_token = self.expect_binding_name("parameter name")?;
                let param_name = identifier_text(&param_name_token.kind).unwrap().to_owned();
                self.expect_punctuation(TokenKind::Colon, "`:`")?;
                let ty = self.parse_type()?;
                params.push(Param {
                    name: param_name,
                    ty,
                    span: param_name_token.span,
                });
                if !self.consume_punctuation(TokenKind::Comma) {
                    break;
                }
            }
        }
        self.expect_punctuation(TokenKind::CloseParen, "`)`")?;
        Ok(params)
    }

    fn parse_function_body(
        &mut self,
        start: Span,
        name_token: Token,
        params: Vec<Param>,
        exported: bool,
        external: bool,
    ) -> Result<FunctionDecl, Diagnostic> {
        let name = identifier_text(&name_token.kind).unwrap().to_owned();
        let return_type = if self.consume_punctuation(TokenKind::Colon) {
            self.parse_type()?
        } else {
            TypeRef {
                name: "void".to_owned(),
                args: Vec::new(),
                span: self.previous().span,
            }
        };
        let (body, end, link_name) = if external {
            let link_name = if self.consume_word("from") {
                let token = self.expect_string("link symbol")?;
                Some(string_text(&token.kind).unwrap().to_owned())
            } else {
                None
            };
            let end = self.expect_semicolon()?;
            (None, end.span, link_name)
        } else {
            if self.check_punctuation(&TokenKind::Semicolon) || self.at_word("from") {
                return Err(Diagnostic::new(
                    name_token.span,
                    "a function without a body needs `declare fn` for a native extern",
                ));
            }
            let body = self.parse_block()?;
            let end = body.span;
            (Some(body), end, None)
        };
        Ok(FunctionDecl {
            name,
            name_span: name_token.span,
            params,
            return_type,
            body,
            exported,
            external,
            link_name,
            span: start.join(end),
        })
    }

    fn parse_type(&mut self) -> Result<TypeRef, Diagnostic> {
        let name_token = self.expect_identifier("type name")?;
        let name = identifier_text(&name_token.kind).unwrap().to_owned();
        let mut args = Vec::new();
        let mut end = name_token.span;
        if !matches!(
            name.as_str(),
            "void" | "boolean" | "number" | "u8" | "u32" | "i32" | "usize" | "string"
        ) && self.consume_punctuation(TokenKind::Less)
        {
            if self.check_punctuation(&TokenKind::Greater) {
                return Err(self.error_here("generic type arguments cannot be empty"));
            }
            loop {
                let argument = if let TokenKind::Number(value) = self.current().kind {
                    if !value.is_finite() || value < 0.0 || value.fract() != 0.0 {
                        return Err(
                            self.error_here("numeric type arguments must be non-negative integers")
                        );
                    }
                    self.advance();
                    TypeArg::Const(value as u64)
                } else {
                    TypeArg::Type(self.parse_type()?)
                };
                args.push(argument);
                if !self.consume_punctuation(TokenKind::Comma) {
                    break;
                }
            }
            end = self.expect_punctuation(TokenKind::Greater, "`>`")?.span;
        }
        Ok(TypeRef {
            name,
            args,
            span: name_token.span.join(end),
        })
    }

    fn parse_block(&mut self) -> Result<Block, Diagnostic> {
        let start = self.expect_punctuation(TokenKind::OpenBrace, "`{`")?.span;
        let mut statements = Vec::new();
        while !self.check_punctuation(&TokenKind::CloseBrace) {
            if self.at_eof() {
                return Err(self.error_here("unterminated block"));
            }
            statements.push(self.parse_statement()?);
        }
        let end = self.expect_punctuation(TokenKind::CloseBrace, "`}`")?.span;
        Ok(Block {
            statements,
            span: start.join(end),
        })
    }

    fn parse_statement(&mut self) -> Result<Stmt, Diagnostic> {
        if self.check_punctuation(&TokenKind::OpenBrace) {
            let block = self.parse_block()?;
            return Ok(Stmt {
                span: block.span,
                kind: StmtKind::Block(block),
            });
        }
        if self.consume_word("let") {
            return self.parse_var_decl(true, true);
        }
        if self.consume_word("const") {
            return self.parse_var_decl(false, true);
        }
        if self.consume_word("return") {
            let start = self.previous().span;
            let value = if self.check_punctuation(&TokenKind::Semicolon) {
                None
            } else {
                Some(self.parse_expression()?)
            };
            let end = self.expect_semicolon()?;
            return Ok(Stmt {
                kind: StmtKind::Return(value),
                span: start.join(end.span),
            });
        }
        if self.at_word("break") || self.at_word("continue") {
            let start = self.current().span;
            let kind = if self.consume_word("break") {
                StmtKind::Break
            } else {
                self.advance();
                StmtKind::Continue
            };
            let end = self.expect_semicolon()?.span;
            return Ok(Stmt {
                kind,
                span: start.join(end),
            });
        }
        if self.consume_word("if") {
            let start = self.previous().span;
            let condition = self.parse_if_condition()?;
            let then_branch = Box::new(self.parse_statement()?);
            let else_branch = if self.consume_word("else") {
                Some(Box::new(self.parse_statement()?))
            } else {
                None
            };
            let end = else_branch
                .as_ref()
                .map_or(then_branch.span, |branch| branch.span);
            return Ok(Stmt {
                kind: StmtKind::If {
                    condition,
                    then_branch,
                    else_branch,
                },
                span: start.join(end),
            });
        }
        if self.consume_word("switch") {
            return self.parse_switch();
        }
        if self.consume_word("while") {
            let start = self.previous().span;
            self.expect_punctuation(TokenKind::OpenParen, "`(`")?;
            let condition = self.parse_expression()?;
            self.expect_punctuation(TokenKind::CloseParen, "`)`")?;
            let body = Box::new(self.parse_statement()?);
            let end = body.span;
            return Ok(Stmt {
                kind: StmtKind::While { condition, body },
                span: start.join(end),
            });
        }
        if self.consume_word("for") {
            return self.parse_for();
        }
        if self.at_word("unsafe") {
            return self.parse_unsafe();
        }
        self.parse_expression_statement(true)
    }

    fn parse_if_condition(&mut self) -> Result<Expr, Diagnostic> {
        if self.consume_punctuation(TokenKind::OpenParen) {
            let opening = self.previous().span;
            let condition = self.parse_expression()?;
            let closing = self.expect_punctuation(TokenKind::CloseParen, "`)`")?.span;

            // A call or index may also begin the old single-statement branch.
            // Only use that continuation as part of the condition if it leads to a block.
            if self.at_if_condition_continuation() {
                let grouped = Expr {
                    span: opening.join(closing),
                    kind: condition.kind.clone(),
                };
                let mut operator_edges = Vec::new();
                let mut probe = Parser::new(self.tokens, |start, end| {
                    operator_edges.push((start, end));
                });
                probe.position = self.position;
                let continued = probe
                    .parse_postfix_tail(grouped)
                    .and_then(|prefix| probe.parse_binary_tail(0, prefix));
                if let Ok(continued) = continued
                    && probe.check_punctuation(&TokenKind::OpenBrace)
                {
                    self.position = probe.position;
                    for (start, end) in operator_edges {
                        (self.visit_binary_operator)(start, end);
                    }
                    return Ok(continued);
                }
            }
            return Ok(condition);
        }

        let condition = self.parse_expression()?;
        if !self.check_punctuation(&TokenKind::OpenBrace) {
            return Err(self.error_here("an unparenthesized if condition requires a block"));
        }
        Ok(condition)
    }

    fn at_if_condition_continuation(&self) -> bool {
        matches!(
            self.current().kind,
            TokenKind::OpenParen | TokenKind::OpenBracket | TokenKind::Dot
        ) || self.binary_operator(0).is_some()
            || self.at_word("as")
    }

    fn parse_switch(&mut self) -> Result<Stmt, Diagnostic> {
        let start = self.previous().span;
        self.expect_punctuation(TokenKind::OpenParen, "`(`")?;
        let selector = self.parse_expression()?;
        self.expect_punctuation(TokenKind::CloseParen, "`)`")?;
        self.expect_punctuation(TokenKind::OpenBrace, "`{`")?;

        let mut arms = Vec::new();
        while !self.check_punctuation(&TokenKind::CloseBrace) {
            if self.at_eof() {
                return Err(self.error_here("unterminated switch"));
            }
            let arm_start = self.current().span;
            let label = if self.consume_word("case") {
                Some(self.parse_expression()?)
            } else if self.consume_word("default") {
                None
            } else {
                return Err(self.error_here("expected `case` or `default` in switch"));
            };
            self.expect_punctuation(TokenKind::Colon, "`:`")?;
            if !self.check_punctuation(&TokenKind::OpenBrace) {
                let error = self.error_here(if label.is_some() {
                    "switch case body must be a block"
                } else {
                    "switch default body must be a block"
                });
                return Err(error.with_code(if label.is_some() {
                    "invalid_switch_case"
                } else {
                    "invalid_switch_default"
                }));
            }
            let body = self.parse_block()?;
            let span = arm_start.join(body.span);
            arms.push(SwitchArm { label, body, span });
        }
        let end = self.expect_punctuation(TokenKind::CloseBrace, "`}`")?.span;
        Ok(Stmt {
            kind: StmtKind::Switch { selector, arms },
            span: start.join(end),
        })
    }

    fn parse_unsafe(&mut self) -> Result<Stmt, Diagnostic> {
        let start = self.expect_word("unsafe")?.span;
        self.expect_punctuation(TokenKind::OpenParen, "`(`")?;
        self.expect_punctuation(TokenKind::OpenParen, "`(`")?;
        self.expect_punctuation(TokenKind::CloseParen, "`)`")?;
        self.expect_punctuation(TokenKind::FatArrow, "`=>`")?;
        let block = self.parse_block()?;
        let end = self.expect_punctuation(TokenKind::CloseParen, "`)`")?.span;
        self.consume_punctuation(TokenKind::Semicolon);
        Ok(Stmt {
            kind: StmtKind::Unsafe(block),
            span: start.join(end),
        })
    }

    fn parse_var_decl(&mut self, mutable: bool, with_semicolon: bool) -> Result<Stmt, Diagnostic> {
        let start = self.previous().span;
        let name_token = self.expect_binding_name("variable name")?;
        let name = identifier_text(&name_token.kind).unwrap().to_owned();
        let ty = if self.consume_punctuation(TokenKind::Colon) {
            Some(self.parse_type()?)
        } else {
            None
        };
        let init = if self.consume_punctuation(TokenKind::Assign) {
            Some(self.parse_expression()?)
        } else {
            None
        };
        let end = if with_semicolon {
            self.expect_semicolon()?.span
        } else {
            init.as_ref().map_or(name_token.span, |value| value.span)
        };
        Ok(Stmt {
            kind: StmtKind::VarDecl(VarDecl {
                name,
                name_span: name_token.span,
                mutable,
                ty,
                init,
            }),
            span: start.join(end),
        })
    }

    fn parse_for(&mut self) -> Result<Stmt, Diagnostic> {
        let start = self.previous().span;
        self.expect_punctuation(TokenKind::OpenParen, "`(`")?;
        let init = if self.consume_punctuation(TokenKind::Semicolon) {
            None
        } else if self.consume_word("let") {
            Some(Box::new(self.parse_var_decl(true, true)?))
        } else if self.consume_word("const") {
            Some(Box::new(self.parse_var_decl(false, true)?))
        } else {
            let statement = self.parse_expression_statement(true)?;
            Some(Box::new(statement))
        };
        let condition = if self.check_punctuation(&TokenKind::Semicolon) {
            None
        } else {
            Some(self.parse_expression()?)
        };
        self.expect_punctuation(TokenKind::Semicolon, "`;`")?;
        let update = if self.check_punctuation(&TokenKind::CloseParen) {
            None
        } else {
            Some(Box::new(self.parse_expression_statement(false)?))
        };
        self.expect_punctuation(TokenKind::CloseParen, "`)`")?;
        let body = Box::new(self.parse_statement()?);
        let end = body.span;
        Ok(Stmt {
            kind: StmtKind::For {
                init,
                condition,
                update,
                body,
            },
            span: start.join(end),
        })
    }

    fn parse_expression_statement(&mut self, require_semicolon: bool) -> Result<Stmt, Diagnostic> {
        let expression = self.parse_expression()?;
        let start = expression.span;
        if self.consume_punctuation(TokenKind::Assign) {
            let value = self.parse_expression()?;
            let end = if require_semicolon {
                self.expect_semicolon()?.span
            } else {
                value.span
            };
            return Ok(Stmt {
                kind: StmtKind::Assign {
                    target: expression,
                    value,
                },
                span: start.join(end),
            });
        }
        let delta = if self.consume_punctuation(TokenKind::PlusPlus) {
            Some(1)
        } else if self.consume_punctuation(TokenKind::MinusMinus) {
            Some(-1)
        } else {
            None
        };
        let end = if require_semicolon {
            self.expect_semicolon()?.span
        } else {
            self.previous().span
        };
        if let Some(delta) = delta {
            return Ok(Stmt {
                kind: StmtKind::IncDec {
                    target: expression,
                    delta,
                },
                span: start.join(end),
            });
        }
        Ok(Stmt {
            kind: StmtKind::Expr(expression),
            span: start.join(end),
        })
    }

    fn parse_expression(&mut self) -> Result<Expr, Diagnostic> {
        self.parse_binary_expression(0)
    }

    fn parse_binary_expression(&mut self, minimum_precedence: u8) -> Result<Expr, Diagnostic> {
        let expression = self.parse_unary()?;
        self.parse_binary_tail(minimum_precedence, expression)
    }

    fn parse_binary_tail(
        &mut self,
        minimum_precedence: u8,
        mut expression: Expr,
    ) -> Result<Expr, Diagnostic> {
        loop {
            if self.at_word("as") && minimum_precedence <= 4 {
                self.advance();
                let ty = self.parse_type()?;
                expression = Expr {
                    span: expression.span.join(ty.span),
                    kind: ExprKind::Cast {
                        value: Box::new(expression),
                        ty,
                    },
                };
                continue;
            }
            let Some((operator, precedence, width)) = self.binary_operator(minimum_precedence)
            else {
                break;
            };
            (self.visit_binary_operator)(self.position, self.position + width);
            self.position += width;
            let right = self.parse_binary_expression(precedence + 1)?;
            expression = binary(operator, expression, right);
        }
        Ok(expression)
    }

    fn binary_operator(&self, minimum_precedence: u8) -> Option<(BinaryOp, u8, usize)> {
        if minimum_precedence <= 8 && self.current().span.end == self.peek_token(1).span.start {
            match (&self.current().kind, &self.peek_token(1).kind) {
                (TokenKind::Less, TokenKind::Less) => return Some((BinaryOp::ShiftLeft, 8, 2)),
                (TokenKind::Greater, TokenKind::Greater) => {
                    return Some((BinaryOp::ShiftRight, 8, 2));
                }
                _ => {}
            }
        }
        let (op, precedence) = match self.current().kind {
            TokenKind::LogicalOr => (BinaryOp::LogicalOr, 1),
            TokenKind::LogicalAnd => (BinaryOp::LogicalAnd, 2),
            TokenKind::Pipe => (BinaryOp::BitOr, 3),
            TokenKind::Caret => (BinaryOp::BitXor, 4),
            TokenKind::Ampersand => (BinaryOp::BitAnd, 5),
            TokenKind::EqualEqual | TokenKind::StrictEqual => (BinaryOp::Equal, 6),
            TokenKind::BangEqual | TokenKind::StrictNotEqual => (BinaryOp::NotEqual, 6),
            TokenKind::Less => (BinaryOp::Less, 7),
            TokenKind::LessEqual => (BinaryOp::LessEqual, 7),
            TokenKind::Greater => (BinaryOp::Greater, 7),
            TokenKind::GreaterEqual => (BinaryOp::GreaterEqual, 7),
            TokenKind::Plus => (BinaryOp::Add, 9),
            TokenKind::Minus => (BinaryOp::Subtract, 9),
            TokenKind::Star => (BinaryOp::Multiply, 10),
            TokenKind::Slash => (BinaryOp::Divide, 10),
            TokenKind::Percent => (BinaryOp::Remainder, 10),
            _ => return None,
        };
        (precedence >= minimum_precedence).then_some((op, precedence, 1))
    }

    fn parse_unary(&mut self) -> Result<Expr, Diagnostic> {
        if self.consume_punctuation(TokenKind::Minus) {
            let operator = self.previous().span;
            let operand = self.parse_unary()?;
            return Ok(Expr {
                span: operator.join(operand.span),
                kind: ExprKind::Unary {
                    op: UnaryOp::Negate,
                    operand: Box::new(operand),
                },
            });
        }
        if self.consume_punctuation(TokenKind::Bang) {
            let operator = self.previous().span;
            let operand = self.parse_unary()?;
            return Ok(Expr {
                span: operator.join(operand.span),
                kind: ExprKind::Unary {
                    op: UnaryOp::Not,
                    operand: Box::new(operand),
                },
            });
        }
        if self.consume_punctuation(TokenKind::Tilde) {
            let operator = self.previous().span;
            let operand = self.parse_unary()?;
            return Ok(Expr {
                span: operator.join(operand.span),
                kind: ExprKind::Unary {
                    op: UnaryOp::BitNot,
                    operand: Box::new(operand),
                },
            });
        }
        self.parse_postfix()
    }

    fn parse_postfix(&mut self) -> Result<Expr, Diagnostic> {
        let expression = self.parse_primary()?;
        self.parse_postfix_tail(expression)
    }

    fn parse_postfix_tail(&mut self, mut expression: Expr) -> Result<Expr, Diagnostic> {
        loop {
            if self.consume_punctuation(TokenKind::OpenParen) {
                self.standard.record(&expression);
                let (args, end) = self.parse_arguments()?;
                expression = Expr {
                    span: expression.span.join(end),
                    kind: ExprKind::Call {
                        callee: Box::new(expression),
                        args,
                    },
                };
                continue;
            }
            if self.consume_punctuation(TokenKind::OpenBracket) {
                let index = self.parse_expression()?;
                let end = self
                    .expect_punctuation(TokenKind::CloseBracket, "`]`")?
                    .span;
                expression = Expr {
                    span: expression.span.join(end),
                    kind: ExprKind::Index {
                        base: Box::new(expression),
                        index: Box::new(index),
                    },
                };
                continue;
            }
            if self.consume_punctuation(TokenKind::Dot) {
                let name_token = self.expect_identifier("member name")?;
                let name = identifier_text(&name_token.kind).unwrap().to_owned();
                expression = Expr {
                    span: expression.span.join(name_token.span),
                    kind: ExprKind::Member {
                        base: Box::new(expression),
                        name,
                        name_span: name_token.span,
                    },
                };
                continue;
            }
            break;
        }
        Ok(expression)
    }

    fn parse_arguments(&mut self) -> Result<(Vec<Expr>, Span), Diagnostic> {
        let mut args = Vec::new();
        if !self.check_punctuation(&TokenKind::CloseParen) {
            loop {
                args.push(self.parse_expression()?);
                if !self.consume_punctuation(TokenKind::Comma) {
                    break;
                }
            }
        }
        let end = self.expect_punctuation(TokenKind::CloseParen, "`)`")?.span;
        Ok((args, end))
    }

    fn parse_primary(&mut self) -> Result<Expr, Diagnostic> {
        let token = self.current().clone();
        match token.kind {
            TokenKind::Number(value) => {
                self.advance();
                Ok(Expr {
                    kind: ExprKind::Number(value),
                    span: token.span,
                })
            }
            TokenKind::String(value) => {
                self.advance();
                Ok(Expr {
                    kind: ExprKind::String(value),
                    span: token.span,
                })
            }
            TokenKind::TemplateStart => self.parse_template(),
            TokenKind::Identifier(ref value) if value == "true" => {
                self.advance();
                Ok(Expr {
                    kind: ExprKind::Bool(true),
                    span: token.span,
                })
            }
            TokenKind::Identifier(ref value) if value == "false" => {
                self.advance();
                Ok(Expr {
                    kind: ExprKind::Bool(false),
                    span: token.span,
                })
            }
            TokenKind::Identifier(ref word) if word == "this" => {
                Err(self.error_here("this requires a supported instance method"))
            }
            TokenKind::Identifier(ref word) if word == "new" => {
                Err(self.error_here("class construction is not supported"))
            }
            TokenKind::Identifier(ref value) => {
                let value = value.clone();
                self.advance();
                Ok(Expr {
                    kind: ExprKind::Ident(value),
                    span: token.span,
                })
            }
            TokenKind::OpenParen => {
                self.advance();
                let expression = self.parse_expression()?;
                let end = self.expect_punctuation(TokenKind::CloseParen, "`)`")?.span;
                Ok(Expr {
                    span: token.span.join(end),
                    kind: expression.kind,
                })
            }
            TokenKind::OpenBracket => self.parse_array_literal(),
            TokenKind::OpenBrace => self.parse_record_literal(),
            _ => Err(self.error_here("expected an expression")),
        }
    }

    fn parse_template(&mut self) -> Result<Expr, Diagnostic> {
        let start = self
            .expect_punctuation(TokenKind::TemplateStart, "opening backtick")?
            .span;
        let mut parts = Vec::new();
        while !self.check_punctuation(&TokenKind::TemplateEnd) {
            let token = self.current().clone();
            if let TokenKind::TemplateText(value) = token.kind {
                self.advance();
                parts.push(Expr {
                    kind: ExprKind::String(value),
                    span: token.span,
                });
            } else {
                self.expect_punctuation(TokenKind::TemplateExprStart, "`${` or closing backtick")?;
                parts.push(self.parse_expression()?);
                self.expect_punctuation(TokenKind::TemplateExprEnd, "`}` after interpolation")?;
            }
        }
        let end = self
            .expect_punctuation(TokenKind::TemplateEnd, "closing backtick")?
            .span;
        Ok(Expr {
            kind: ExprKind::Template(parts),
            span: start.join(end),
        })
    }

    fn parse_record_literal(&mut self) -> Result<Expr, Diagnostic> {
        let start = self.expect_punctuation(TokenKind::OpenBrace, "`{`")?.span;
        let mut fields = Vec::new();
        while !self.check_punctuation(&TokenKind::CloseBrace) {
            let token = self.expect_identifier("field name")?;
            let name = identifier_text(&token.kind).unwrap().to_owned();
            let value = if matches!(
                self.current().kind,
                TokenKind::Comma | TokenKind::CloseBrace
            ) && !matches!(
                name.as_str(),
                "true" | "false" | "null" | "this" | "new" | "break" | "continue"
            ) {
                Expr {
                    kind: ExprKind::Ident(name.clone()),
                    span: token.span,
                }
            } else {
                self.expect_punctuation(TokenKind::Colon, "`:`")?;
                self.parse_expression()?
            };
            fields.push((name, value));
            if !self.consume_punctuation(TokenKind::Comma) {
                break;
            }
        }
        let end = self.expect_punctuation(TokenKind::CloseBrace, "`}`")?.span;
        Ok(Expr {
            kind: ExprKind::Record(fields),
            span: start.join(end),
        })
    }

    fn parse_array_literal(&mut self) -> Result<Expr, Diagnostic> {
        let start = self.expect_punctuation(TokenKind::OpenBracket, "`[`")?.span;
        let mut elements = Vec::new();
        if !self.check_punctuation(&TokenKind::CloseBracket) {
            loop {
                elements.push(self.parse_expression()?);
                if !self.consume_punctuation(TokenKind::Comma) {
                    break;
                }
            }
        }
        let end = self
            .expect_punctuation(TokenKind::CloseBracket, "`]`")?
            .span;
        Ok(Expr {
            kind: ExprKind::Array(elements),
            span: start.join(end),
        })
    }

    fn expect_identifier(&mut self, description: &str) -> Result<Token, Diagnostic> {
        if matches!(self.current().kind, TokenKind::Identifier(_)) {
            let token = self.current().clone();
            self.advance();
            Ok(token)
        } else {
            Err(self.error_here(format!("expected {description}")))
        }
    }

    fn expect_string(&mut self, description: &str) -> Result<Token, Diagnostic> {
        if matches!(self.current().kind, TokenKind::String(_)) {
            let token = self.current().clone();
            self.advance();
            Ok(token)
        } else {
            Err(self.error_here(format!("expected {description}")))
        }
    }

    fn expect_binding_name(&mut self, description: &str) -> Result<Token, Diagnostic> {
        let token = self.expect_identifier(description)?;
        if identifier_text(&token.kind) == Some("this") {
            return Err(Diagnostic::new(
                token.span,
                "`this` is reserved for method receivers",
            ));
        }
        if identifier_text(&token.kind) == Some("new") {
            return Err(Diagnostic::new(
                token.span,
                "`new` is reserved for constructor calls",
            ));
        }
        if let Some(word @ ("break" | "continue")) = identifier_text(&token.kind) {
            return Err(Diagnostic::new(
                token.span,
                format!("`{word}` is reserved for loop control"),
            ));
        }
        Ok(token)
    }

    fn expect_word(&mut self, word: &str) -> Result<Token, Diagnostic> {
        if self.at_word(word) {
            let token = self.current().clone();
            self.advance();
            Ok(token)
        } else {
            Err(self.error_here(format!("expected `{word}`")))
        }
    }

    fn consume_word(&mut self, word: &str) -> bool {
        if self.at_word(word) {
            self.advance();
            true
        } else {
            false
        }
    }

    fn at_word(&self, word: &str) -> bool {
        matches!(&self.current().kind, TokenKind::Identifier(value) if value == word)
    }

    fn expect_semicolon(&mut self) -> Result<Token, Diagnostic> {
        self.expect_punctuation(TokenKind::Semicolon, "`;`")
    }

    fn expect_punctuation(
        &mut self,
        kind: TokenKind,
        description: &str,
    ) -> Result<Token, Diagnostic> {
        if self.check_punctuation(&kind) {
            let token = self.current().clone();
            self.advance();
            Ok(token)
        } else {
            Err(self.error_here(format!("expected {description}")))
        }
    }

    fn consume_punctuation(&mut self, kind: TokenKind) -> bool {
        if self.check_punctuation(&kind) {
            self.advance();
            true
        } else {
            false
        }
    }

    fn check_punctuation(&self, kind: &TokenKind) -> bool {
        std::mem::discriminant(&self.current().kind) == std::mem::discriminant(kind)
    }

    fn current(&self) -> &Token {
        &self.tokens[self.position]
    }

    fn peek_token(&self, distance: usize) -> &Token {
        &self.tokens[(self.position + distance).min(self.tokens.len() - 1)]
    }

    fn previous(&self) -> &Token {
        &self.tokens[self.position.saturating_sub(1)]
    }

    fn advance(&mut self) {
        if !self.at_eof() {
            self.position += 1;
        }
    }

    fn at_eof(&self) -> bool {
        matches!(self.current().kind, TokenKind::Eof)
    }

    fn error_here(&self, message: impl Into<String>) -> Diagnostic {
        Diagnostic::new(self.current().span, message)
    }
}

fn binary(operator: BinaryOp, left: Expr, right: Expr) -> Expr {
    let span = left.span.join(right.span);
    Expr {
        kind: ExprKind::Binary {
            op: operator,
            left: Box::new(left),
            right: Box::new(right),
        },
        span,
    }
}

fn identifier_text(kind: &TokenKind) -> Option<&str> {
    match kind {
        TokenKind::Identifier(value) => Some(value),
        _ => None,
    }
}

fn string_text(kind: &TokenKind) -> Option<&str> {
    match kind {
        TokenKind::String(value) => Some(value),
        _ => None,
    }
}

#[cfg(test)]
mod tests {
    use crate::ast::{ExprKind, Item, StmtKind};
    use crate::lexer::lex;

    use super::parse;

    #[test]
    fn parses_function_with_loop() {
        let source = r#"
            fn sum(xs: Slice<u32>): u32 {
                let total: u32 = 0;
                for (let i: usize = 0; i < xs.length; i++) {
                    total = total + xs[i];
                }
                return total;
            }
        "#;
        let module = parse(lex(0, source).unwrap()).unwrap();
        let Item::Function(function) = &module.items[0] else {
            panic!("expected function");
        };
        let body = function.body.as_ref().unwrap();
        assert!(matches!(body.statements[1].kind, StmtKind::For { .. }));
    }

    #[test]
    fn parses_imports_and_arrays() {
        let source = r#"
            import { sum } from "./core";
            export fn main(): i32 {
                const xs: Array<u32, 3> = [1, 2, 3];
                return sum(xs);
            }
        "#;
        let module = parse(lex(0, source).unwrap()).unwrap();
        assert_eq!(module.items.len(), 2);
    }

    #[test]
    fn parses_switch_cases_with_block_bodies() {
        let source = r#"
            type Value = { kind: "int"; number: u32; } | { kind: "none"; };
            fn read(value: Value): u32 {
                switch (value.kind) {
                    case "int": {
                        return value.number;
                    }
                    case "none": {
                        return 0;
                    }
                    default: {
                        return 1;
                    }
                }
            }
        "#;
        let module = parse(lex(0, source).unwrap()).unwrap();
        let Item::Function(function) = &module.items[1] else {
            panic!("expected function");
        };
        let body = function.body.as_ref().unwrap();
        let StmtKind::Switch { selector, arms } = &body.statements[0].kind else {
            panic!("expected switch");
        };
        assert!(matches!(
            selector.kind,
            ExprKind::Member { ref name, .. } if name == "kind"
        ));
        assert_eq!(arms.len(), 3);
        assert!(matches!(
            arms[0].label.as_ref().map(|label| &label.kind),
            Some(ExprKind::String(label)) if label == "int"
        ));
        assert!(arms[2].label.is_none());
        assert_eq!(arms[0].body.statements.len(), 1);
    }

    #[test]
    fn rejects_switch_arms_without_block_bodies() {
        let source = r#"
            fn read(value: Value): u32 {
                switch (value.kind) {
                    case "int": return value.number;
                }
            }
        "#;
        let error = parse(lex(0, source).unwrap()).unwrap_err();
        assert_eq!(error.code, Some("invalid_switch_case"));
        assert!(
            error.message.contains("switch case body must be a block"),
            "{}",
            error.message
        );
    }
}
