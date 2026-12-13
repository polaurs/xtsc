use std::borrow::Cow;
use std::collections::{BTreeSet, HashMap};
use std::sync::Arc;

use crate::ast::{
    BinaryOp, Block as AstBlock, Expr as AstExpr, ExprKind as AstExprKind, FunctionDecl,
    ImportBindings, Item, Stmt as AstStmt, StmtKind as AstStmtKind, TagValue, TypeArg, TypeDecl,
    TypeDeclKind, TypeField, TypeFieldType, TypeRef, UnaryOp, VarDecl,
};
use crate::diagnostic::{CompileError, Diagnostic, Span};
use crate::loader::CompilationUnit;

pub type FunctionId = usize;
pub type ExternId = usize;
pub type LocalId = usize;

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum EntryPolicy {
    None,
    Optional,
    Required,
}

#[derive(Clone, Debug, Eq, Hash, Ord, PartialEq, PartialOrd)]
pub enum Type {
    Void,
    Bool,
    Number,
    U8,
    U32,
    I32,
    Usize,
    String,
    Ptr(Box<Type>),
    Slice(Box<Type>),
    MutSlice(Box<Type>),
    Array(Box<Type>, usize),
    Record(Arc<RecordType>),
    Union(Arc<UnionType>),
}

#[derive(Clone, Debug, Eq, Hash, Ord, PartialEq, PartialOrd)]
pub struct RecordType {
    pub name: String,
    pub c_name: String,
    pub fields: Vec<(String, Type)>,
    pub readonly_fields: BTreeSet<String>,
    pub contains_ptr: bool,
    pub contains_union: bool,
    pub abi_fields_valid: bool,
}

#[derive(Clone, Debug, Eq, Hash, Ord, PartialEq, PartialOrd)]
pub struct UnionType {
    pub name: String,
    pub c_name: String,
    pub discriminant: String,
    pub variants: Vec<UnionVariant>,
    pub contains_ptr: bool,
}

#[derive(Clone, Debug, Eq, Hash, Ord, PartialEq, PartialOrd)]
pub struct UnionVariant {
    pub tag: TagValue,
    pub fields: Vec<(String, Type)>,
    pub readonly_fields: BTreeSet<String>,
}

impl UnionType {
    fn discriminant_type(&self) -> Type {
        match self.variants[0].tag {
            TagValue::String(_) => Type::String,
            TagValue::Bool(_) => Type::Bool,
        }
    }
}

impl Type {
    pub fn abi_key(&self) -> String {
        match self {
            Type::Record(record) => record.c_name.clone(),
            Type::Union(union) => union.c_name.clone(),
            Type::Ptr(inner) => format!("Ptr<{}>", inner.abi_key()),
            _ => self.display_name(),
        }
    }
    pub fn display_name(&self) -> String {
        match self {
            Type::Void => "void".to_owned(),
            Type::Bool => "boolean".to_owned(),
            Type::Number => "number".to_owned(),
            Type::U8 => "u8".to_owned(),
            Type::U32 => "u32".to_owned(),
            Type::I32 => "i32".to_owned(),
            Type::Usize => "usize".to_owned(),
            Type::String => "string".to_owned(),
            Type::Ptr(inner) => format!("Ptr<{}>", inner.display_name()),
            Type::Slice(inner) => format!("Slice<{}>", inner.display_name()),
            Type::MutSlice(inner) => format!("MutSlice<{}>", inner.display_name()),
            Type::Array(inner, length) => {
                format!("Array<{}, {length}>", inner.display_name())
            }
            Type::Record(record) => record.name.clone(),
            Type::Union(union) => union.name.clone(),
        }
    }

    pub(crate) fn contains_union(&self) -> bool {
        match self {
            Type::Union(_) => true,
            Type::Record(record) => record.contains_union,
            Type::Ptr(inner) => inner.contains_union(),
            _ => false,
        }
    }

    fn is_integer(&self) -> bool {
        matches!(self, Type::U8 | Type::U32 | Type::I32 | Type::Usize)
    }

    fn is_numeric(&self) -> bool {
        self.is_integer() || matches!(self, Type::Number)
    }

    fn is_primitive(&self) -> bool {
        matches!(
            self,
            Type::Bool
                | Type::Number
                | Type::U8
                | Type::U32
                | Type::I32
                | Type::Usize
                | Type::String
        )
    }

    fn slice_element(&self) -> Option<&Type> {
        match self {
            Type::Slice(element) | Type::MutSlice(element) | Type::Array(element, _) => {
                Some(element)
            }
            _ => None,
        }
    }
}

#[derive(Clone, Debug)]
pub struct Program {
    pub functions: Vec<Function>,
    pub externs: Vec<ExternFunction>,
    pub entry: Option<FunctionId>,
    pub used_slice_types: BTreeSet<Type>,
    pub aggregate_types: Vec<Type>,
}

#[derive(Clone, Debug, Default)]
pub(crate) struct EditorSummary {
    interface: Vec<u8>,
    function_sources: Vec<Arc<str>>,
    function_spans: Vec<Span>,
    function_hints: Vec<Vec<InferredLocal>>,
}

#[derive(Debug)]
pub(crate) struct EditorCheck {
    pub hints: Vec<InferredLocal>,
    pub summary: EditorSummary,
    pub reused_functions: usize,
    pub total_functions: usize,
}

#[derive(Clone, Debug)]
pub struct InferredLocal {
    pub name: String,
    pub name_span: Span,
    pub ty: Type,
}

impl Program {
    pub fn inferred_locals(&self) -> Vec<InferredLocal> {
        let mut locals = Vec::new();
        for function in &self.functions {
            collect_inferred_locals(&function.body, &mut locals);
        }
        locals
    }
}

#[derive(Clone, Debug)]
pub struct Function {
    pub id: FunctionId,
    pub name: String,
    pub c_name: String,
    pub exported: bool,
    pub(crate) in_library: bool,
    pub params: Vec<Parameter>,
    pub return_type: Type,
    pub body: Block,
    pub span: Span,
}

impl Function {
    pub(crate) fn native_export(&self) -> bool {
        self.exported
            && !self.return_type.contains_union()
            && !self
                .params
                .iter()
                .any(|parameter| parameter.ty.contains_union())
    }
}

#[derive(Clone, Debug)]
pub struct Parameter {
    pub local: LocalId,
    pub name: String,
    pub ty: Type,
}

#[derive(Clone, Debug)]
pub struct ExternFunction {
    pub name: String,
    pub link_name: String,
    pub c_name: String,
    pub params: Vec<Type>,
    pub return_type: Type,
    pub span: Span,
}

#[derive(Clone, Debug)]
pub struct Block {
    pub statements: Vec<Stmt>,
    pub span: Span,
}

#[derive(Clone, Debug)]
pub struct Stmt {
    pub kind: StmtKind,
    pub span: Span,
}

#[derive(Clone, Debug)]
pub enum StmtKind {
    Let {
        local: LocalId,
        name: String,
        name_span: Span,
        ty: Type,
        init: Option<Expr>,
        mutable: bool,
        inferred: bool,
    },
    Return(Option<Expr>),
    Break,
    Continue,
    If {
        condition: Expr,
        then_branch: Box<Stmt>,
        else_branch: Option<Box<Stmt>>,
    },
    Switch {
        selector: Expr,
        arms: Vec<SwitchArm>,
        always_exits: bool,
    },
    While {
        condition: Expr,
        body: Block,
    },
    For {
        init: Option<Box<Stmt>>,
        condition: Option<Expr>,
        update: Option<Box<Stmt>>,
        body: Block,
    },
    Block(Block),
    Unsafe(Block),
    Expr(Expr),
    Assign {
        target: LValue,
        value: Expr,
    },
    IncDec {
        target: LValue,
        delta: i32,
    },
}

#[derive(Clone, Debug)]
pub struct SwitchArm {
    pub variant: Option<usize>,
    pub body: Block,
    pub span: Span,
}

#[derive(Clone, Debug)]
pub struct Expr {
    pub kind: ExprKind,
    pub ty: Type,
    pub span: Span,
}

#[derive(Clone, Debug)]
pub enum ExprKind {
    Number(f64),
    IntLiteral(i128),
    Bool(bool),
    String(Vec<u16>),
    StringConcat(Vec<Expr>),
    ToString(Box<Expr>),
    Local(LocalId),
    ArrayLiteral(Vec<Expr>),
    RecordLiteral(Vec<(String, Expr)>),
    UnionLiteral {
        variant: usize,
        fields: Vec<(String, Expr)>,
    },
    UnionTag(Box<Expr>),
    UnionTagTest {
        base: Box<Expr>,
        variant: usize,
        negated: bool,
    },
    Field {
        base: Box<Expr>,
        name: String,
        variant: Option<usize>,
    },
    Cast(Box<Expr>),
    Unary {
        op: UnaryOp,
        operand: Box<Expr>,
    },
    Binary {
        op: BinaryOp,
        left: Box<Expr>,
        right: Box<Expr>,
    },
    Call {
        callee: Callee,
        args: Vec<Expr>,
    },
    Index {
        base: LocalId,
        base_type: Type,
        index: Box<Expr>,
        element_type: Type,
    },
    Length {
        base: Box<Expr>,
    },
    SliceFromArray {
        local: LocalId,
        element_type: Type,
        length: usize,
    },
    AddressOf(Box<LValue>),
}

#[derive(Clone, Copy, Debug)]
pub enum Callee {
    User(FunctionId),
    Extern(ExternId),
    Intrinsic(Intrinsic),
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Intrinsic {
    WriteStdout,
    AddressOf,
    PtrRead,
    PtrWrite,
    PtrReadVolatile,
    PtrWriteVolatile,
    PtrOffset,
    PtrIsNull,
    InlineAsm,
    ArgumentCount,
    Argument,
    NullPtr,
    SizeOf,
}

#[derive(Clone, Debug)]
pub enum LValue {
    Field {
        base: Box<LValue>,
        name: String,
        ty: Type,
    },
    Local {
        local: LocalId,
        ty: Type,
    },
    Index {
        base: LocalId,
        base_type: Type,
        index: Expr,
        element_type: Type,
    },
}

#[derive(Clone, Debug)]
struct FunctionSignature {
    params: Vec<Type>,
    return_type: Type,
}

#[derive(Clone, Debug)]
struct FunctionSeed {
    id: FunctionId,
    module_id: usize,
    name: String,
    c_name: String,
    exported: bool,
    decl: FunctionDecl,
    signature: FunctionSignature,
}

#[derive(Clone, Debug, Default)]
struct ModuleSymbols {
    local_functions: HashMap<String, Vec<Callee>>,
    imports: HashMap<String, Vec<Callee>>,
    namespaces: HashMap<String, usize>,
    exports: HashMap<String, Vec<Callee>>,
}

enum OverloadArgument<'a> {
    Inferred(Expr),
    Contextual {
        expression: &'a AstExpr,
        checked: HashMap<String, Option<Expr>>,
    },
}

enum ImplicitConversion {
    IntegerLiteral(i128),
    SliceView { local: LocalId, length: usize },
}

enum ConversionError {
    ArrayNeedsLocal,
    Mismatch,
}

#[derive(Clone, Debug)]
struct LocalBinding {
    id: LocalId,
    ty: Type,
    mutable: bool,
}

#[derive(Clone, Debug)]
struct BlockResult {
    block: Block,
    always_exits: bool,
}

pub fn check(unit: &CompilationUnit, entry_policy: EntryPolicy) -> Result<Program, CompileError> {
    Checker::new(unit).run(entry_policy)
}

pub(crate) fn check_editor(
    unit: &CompilationUnit,
    previous: Option<&EditorSummary>,
) -> Result<EditorCheck, CompileError> {
    Checker::new(unit).run_editor(previous)
}

struct Checker<'a> {
    unit: &'a CompilationUnit,
    functions: Vec<FunctionSeed>,
    externs: Vec<ExternFunction>,
    module_symbols: Vec<ModuleSymbols>,
    local_scopes: Vec<HashMap<String, LocalBinding>>,
    next_local: LocalId,
    unsafe_depth: usize,
    in_loop: bool,
    current_module: usize,
    used_slice_types: BTreeSet<Type>,
    diagnostics: Vec<Diagnostic>,
    type_declarations: HashMap<(usize, String), TypeDecl>,
    aggregate_types: HashMap<(usize, String), Type>,
    resolving_types: BTreeSet<(usize, String)>,
    narrowed: HashMap<LocalId, Vec<usize>>,
}

fn sorted_symbols(map: &HashMap<String, Vec<Callee>>) -> Vec<(&String, &Vec<Callee>)> {
    let mut entries = map.iter().collect::<Vec<_>>();
    entries.sort_by(|left, right| left.0.cmp(right.0));
    entries
}

fn push_usize(output: &mut Vec<u8>, value: usize) {
    output.extend_from_slice(&(value as u64).to_le_bytes());
}

fn push_bytes(output: &mut Vec<u8>, value: &[u8]) {
    push_usize(output, value.len());
    output.extend_from_slice(value);
}

fn push_string(output: &mut Vec<u8>, value: &str) {
    push_bytes(output, value.as_bytes());
}

fn push_tag(output: &mut Vec<u8>, tag: &TagValue) {
    match tag {
        TagValue::String(value) => {
            output.push(0);
            push_string(output, value);
        }
        TagValue::Bool(value) => output.extend([1, u8::from(*value)]),
    }
}

fn push_type(output: &mut Vec<u8>, ty: &Type) {
    match ty {
        Type::Void => output.push(0),
        Type::Bool => output.push(1),
        Type::Number => output.push(2),
        Type::U8 => output.push(3),
        Type::U32 => output.push(4),
        Type::I32 => output.push(5),
        Type::Usize => output.push(6),
        Type::String => output.push(7),
        Type::Ptr(inner) => {
            output.push(8);
            push_type(output, inner);
        }
        Type::Slice(inner) => {
            output.push(9);
            push_type(output, inner);
        }
        Type::MutSlice(inner) => {
            output.push(10);
            push_type(output, inner);
        }
        Type::Array(inner, length) => {
            output.push(11);
            push_type(output, inner);
            push_usize(output, *length);
        }
        Type::Record(record) => {
            output.push(12);
            push_string(output, &record.c_name);
            push_usize(output, record.fields.len());
            for (name, ty) in &record.fields {
                push_string(output, name);
                push_type(output, ty);
                output.push(u8::from(record.readonly_fields.contains(name)));
            }
            output.push(u8::from(record.contains_ptr));
            output.push(u8::from(record.contains_union));
            output.push(u8::from(record.abi_fields_valid));
        }
        Type::Union(union) => {
            output.push(13);
            push_string(output, &union.c_name);
            push_string(output, &union.discriminant);
            push_usize(output, union.variants.len());
            for variant in &union.variants {
                push_tag(output, &variant.tag);
                push_usize(output, variant.fields.len());
                for (name, ty) in &variant.fields {
                    push_string(output, name);
                    push_type(output, ty);
                    output.push(u8::from(variant.readonly_fields.contains(name)));
                }
                output.push(u8::from(
                    variant.readonly_fields.contains(&union.discriminant),
                ));
            }
            output.push(u8::from(union.contains_ptr));
        }
    }
}

fn push_type_fields(output: &mut Vec<u8>, fields: &[TypeField]) {
    push_usize(output, fields.len());
    for field in fields {
        push_string(output, &field.name);
        output.push(u8::from(field.readonly));
        match &field.ty {
            TypeFieldType::Named(reference) => {
                output.push(0);
                push_type_reference(output, reference);
            }
            TypeFieldType::Tag(tag) => {
                output.push(1);
                push_tag(output, tag);
            }
        }
    }
}

fn push_type_reference(output: &mut Vec<u8>, reference: &TypeRef) {
    push_string(output, &reference.name);
    push_usize(output, reference.args.len());
    for argument in &reference.args {
        match argument {
            TypeArg::Type(reference) => {
                output.push(0);
                push_type_reference(output, reference);
            }
            TypeArg::Const(value) => {
                output.push(1);
                output.extend_from_slice(&value.to_le_bytes());
            }
        }
    }
}

fn push_callees(output: &mut Vec<u8>, callees: &[Callee]) {
    push_usize(output, callees.len());
    for callee in callees {
        match callee {
            Callee::User(id) => {
                output.push(0);
                push_usize(output, *id);
            }
            Callee::Extern(id) => {
                output.push(1);
                push_usize(output, *id);
            }
            Callee::Intrinsic(intrinsic) => {
                output.push(2);
                output.push(*intrinsic as u8);
            }
        }
    }
}

impl<'a> Checker<'a> {
    fn new(unit: &'a CompilationUnit) -> Self {
        Self {
            unit,
            functions: Vec::new(),
            externs: Vec::new(),
            module_symbols: vec![ModuleSymbols::default(); unit.modules.len()],
            local_scopes: Vec::new(),
            next_local: 0,
            unsafe_depth: 0,
            in_loop: false,
            current_module: unit.root,
            used_slice_types: BTreeSet::new(),
            diagnostics: Vec::new(),
            type_declarations: HashMap::new(),
            aggregate_types: HashMap::new(),
            resolving_types: BTreeSet::new(),
            narrowed: HashMap::new(),
        }
    }

    fn prepare(&mut self, entry_policy: EntryPolicy) -> Result<Option<FunctionId>, CompileError> {
        self.collect_types();
        self.collect_functions();
        if !self.diagnostics.is_empty() {
            return Err(CompileError::many(std::mem::take(&mut self.diagnostics)));
        }
        self.resolve_imports();
        if !self.diagnostics.is_empty() {
            return Err(CompileError::many(std::mem::take(&mut self.diagnostics)));
        }
        let entry = match entry_policy {
            EntryPolicy::None => None,
            EntryPolicy::Optional => self.find_entry(false),
            EntryPolicy::Required => self.find_entry(true),
        };
        if entry_policy == EntryPolicy::Required && entry.is_none() {
            return Err(CompileError::many(std::mem::take(&mut self.diagnostics)));
        }
        Ok(entry)
    }

    fn run(mut self, entry_policy: EntryPolicy) -> Result<Program, CompileError> {
        let entry = self.prepare(entry_policy)?;
        let mut checked_functions = Vec::with_capacity(self.functions.len());
        for seed in self.functions.clone() {
            self.start_function();
            match self.check_function(&seed) {
                Ok(function) => checked_functions.push(function),
                Err(diagnostics) => self.diagnostics.extend(diagnostics),
            }
        }
        if !self.diagnostics.is_empty() {
            return Err(CompileError::many(self.diagnostics));
        }
        let mut aggregate_types = self.aggregate_types.into_values().collect::<Vec<_>>();
        aggregate_types.sort_by_cached_key(Type::abi_key);
        Ok(Program {
            functions: checked_functions,
            externs: self.externs,
            entry,
            used_slice_types: self.used_slice_types,
            aggregate_types,
        })
    }

    fn run_editor(mut self, previous: Option<&EditorSummary>) -> Result<EditorCheck, CompileError> {
        self.prepare(EntryPolicy::None)?;
        let interface = self.incremental_interface();
        let reusable = previous.filter(|summary| summary.interface == interface);
        let mut hints = Vec::new();
        let mut function_sources = Vec::with_capacity(self.functions.len());
        let mut function_spans = Vec::with_capacity(self.functions.len());
        let mut function_hints = Vec::with_capacity(self.functions.len());
        let mut reused_functions = 0;
        for seed in self.functions.clone() {
            let source = self.incremental_function_source(&seed);
            let reused = reusable.filter(|summary| {
                summary
                    .function_sources
                    .get(seed.id)
                    .is_some_and(|previous_source| Some(previous_source.as_ref()) == source)
                    && summary
                        .function_spans
                        .get(seed.id)
                        .is_some_and(|previous_span| *previous_span == seed.decl.span)
            });
            if let Some(summary) = reused {
                function_sources.push(summary.function_sources[seed.id].clone());
                function_spans.push(summary.function_spans[seed.id]);
                let cached_hints = summary.function_hints[seed.id].clone();
                hints.extend(cached_hints.iter().cloned());
                function_hints.push(cached_hints);
                reused_functions += 1;
                continue;
            }
            function_sources.push(match source {
                Some(source) => Arc::from(source),
                None => Arc::from(format!("{:?}", seed.decl)),
            });
            function_spans.push(seed.decl.span);
            self.start_function();
            match self.check_function(&seed) {
                Ok(function) => {
                    let mut local_hints = Vec::new();
                    collect_inferred_locals(&function.body, &mut local_hints);
                    hints.extend(local_hints.iter().cloned());
                    function_hints.push(local_hints);
                }
                Err(diagnostics) => self.diagnostics.extend(diagnostics),
            }
        }
        if !self.diagnostics.is_empty() {
            return Err(CompileError::many(self.diagnostics));
        }
        let total_functions = self.functions.len();
        Ok(EditorCheck {
            hints,
            summary: EditorSummary {
                interface,
                function_sources,
                function_spans,
                function_hints,
            },
            reused_functions,
            total_functions,
        })
    }

    fn start_function(&mut self) {
        self.local_scopes.clear();
        self.narrowed.clear();
        self.next_local = 0;
        self.unsafe_depth = 0;
    }

    fn incremental_interface(&self) -> Vec<u8> {
        let mut interface = Vec::new();
        push_usize(&mut interface, self.unit.root);
        push_usize(&mut interface, self.unit.std_module.unwrap_or(usize::MAX));
        for (module_id, source) in self.unit.sources.iter().enumerate() {
            push_usize(&mut interface, module_id);
            push_bytes(&mut interface, source.path.to_string_lossy().as_bytes());
        }
        for (module_id, module) in self.unit.modules.iter().enumerate() {
            for item in &module.items {
                if let Item::Import(import) = item {
                    push_usize(&mut interface, module_id);
                    push_string(&mut interface, &import.module);
                    push_usize(&mut interface, import.target.unwrap_or(usize::MAX));
                    match &import.bindings {
                        ImportBindings::Named(names) => {
                            interface.push(0);
                            push_usize(&mut interface, names.len());
                        }
                        ImportBindings::Namespace(name) => {
                            interface.push(1);
                            push_string(&mut interface, &name.name);
                        }
                    }
                    for name in import.bindings.names() {
                        push_string(&mut interface, &name.name);
                    }
                }
            }
        }
        let mut aggregates = self.aggregate_types.iter().collect::<Vec<_>>();
        aggregates.sort_by(|left, right| left.0.cmp(right.0));
        for ((module_id, name), ty) in aggregates {
            push_usize(&mut interface, *module_id);
            push_string(&mut interface, name);
            push_type(&mut interface, ty);
        }
        let mut declarations = self.type_declarations.iter().collect::<Vec<_>>();
        declarations.sort_by(|left, right| left.0.cmp(right.0));
        for ((module_id, name), declaration) in declarations {
            push_usize(&mut interface, *module_id);
            push_string(&mut interface, name);
            interface.push(u8::from(declaration.exported));
            match &declaration.kind {
                TypeDeclKind::Record(fields) => {
                    interface.push(0);
                    push_type_fields(&mut interface, fields);
                }
                TypeDeclKind::Union(variants) => {
                    interface.push(1);
                    push_usize(&mut interface, variants.len());
                    for fields in variants {
                        push_type_fields(&mut interface, fields);
                    }
                }
            }
        }
        for seed in &self.functions {
            push_usize(&mut interface, seed.id);
            push_usize(&mut interface, seed.module_id);
            push_string(&mut interface, &seed.c_name);
            push_string(&mut interface, &seed.name);
            interface.push(u8::from(seed.exported));
            push_type(&mut interface, &seed.signature.return_type);
            push_usize(&mut interface, seed.signature.params.len());
            for parameter in &seed.signature.params {
                push_type(&mut interface, parameter);
            }
            interface.push(u8::from(seed.decl.external));
        }
        for function in &self.externs {
            push_string(&mut interface, &function.c_name);
            push_string(&mut interface, &function.link_name);
            push_type(&mut interface, &function.return_type);
            push_usize(&mut interface, function.params.len());
            for parameter in &function.params {
                push_type(&mut interface, parameter);
            }
            push_usize(&mut interface, function.span.source_id);
        }
        for (module_id, symbols) in self.module_symbols.iter().enumerate() {
            for (name, callees) in sorted_symbols(&symbols.local_functions) {
                push_usize(&mut interface, module_id);
                interface.push(0);
                push_string(&mut interface, name);
                push_callees(&mut interface, callees);
            }
            for (name, callees) in sorted_symbols(&symbols.imports) {
                push_usize(&mut interface, module_id);
                interface.push(1);
                push_string(&mut interface, name);
                push_callees(&mut interface, callees);
            }
            let mut namespaces = symbols.namespaces.iter().collect::<Vec<_>>();
            namespaces.sort_by(|left, right| left.0.cmp(right.0));
            for (name, target) in namespaces {
                push_usize(&mut interface, module_id);
                interface.push(2);
                push_string(&mut interface, name);
                push_usize(&mut interface, *target);
            }
            for (name, callees) in sorted_symbols(&symbols.exports) {
                push_usize(&mut interface, module_id);
                interface.push(3);
                push_string(&mut interface, name);
                push_callees(&mut interface, callees);
            }
        }
        interface
    }

    fn incremental_function_source<'source>(
        &'source self,
        seed: &FunctionSeed,
    ) -> Option<&'source str> {
        let span = seed.decl.span;
        self.unit
            .sources
            .get(span.source_id)
            .and_then(|source| source.text.get(span.start.min(source.text.len())..span.end))
    }

    fn collect_types(&mut self) {
        for (module_id, module) in self.unit.modules.iter().enumerate() {
            for item in &module.items {
                if let Some(declaration) = item.type_declaration() {
                    if matches!(
                        declaration.name.as_str(),
                        "void"
                            | "boolean"
                            | "number"
                            | "u8"
                            | "u32"
                            | "i32"
                            | "usize"
                            | "string"
                            | "Ptr"
                            | "Slice"
                            | "MutSlice"
                            | "Array"
                    ) {
                        self.diagnostics.push(Diagnostic::new(
                            declaration.span,
                            "type name conflicts with a built-in type",
                        ));
                    }
                    if self
                        .type_declarations
                        .insert((module_id, declaration.name.clone()), declaration.clone())
                        .is_some()
                    {
                        self.diagnostics.push(Diagnostic::new(
                            declaration.span,
                            format!("duplicate type `{}`", declaration.name),
                        ));
                    }
                }
            }
        }
        // Resolve in source order so diagnostics and emitted layouts are stable.
        for (module_id, module) in self.unit.modules.iter().enumerate() {
            for item in &module.items {
                if let Some(declaration) = item.type_declaration()
                    && let Err(error) =
                        self.resolve_aggregate(module_id, &declaration.name, declaration.span)
                {
                    self.diagnostics.push(error);
                }
            }
        }
    }

    fn resolve_aggregate(
        &mut self,
        module_id: usize,
        name: &str,
        span: Span,
    ) -> Result<Type, Diagnostic> {
        let key = (module_id, name.to_owned());
        if let Some(ty) = self.aggregate_types.get(&key) {
            return Ok(ty.clone());
        }
        let declaration = self
            .type_declarations
            .get(&key)
            .cloned()
            .ok_or_else(|| Diagnostic::new(span, format!("unknown type `{name}`")))?;
        if !self.resolving_types.insert(key.clone()) {
            return Err(Diagnostic::new(
                span,
                match declaration.kind {
                    TypeDeclKind::Record(_) => "recursive record layouts are not supported yet",
                    TypeDeclKind::Union(_) => "recursive union layouts are not supported yet",
                },
            ));
        }
        let previous_module = self.current_module;
        self.current_module = module_id;
        let root_parent = self.unit.sources[self.unit.root].path.parent();
        let slug = module_slug(module_id, &self.unit.sources[module_id].path, root_parent);
        let result = match &declaration.kind {
            TypeDeclKind::Record(fields) => self.resolve_record(&declaration, &slug, fields),
            TypeDeclKind::Union(variants) => self.resolve_union(&declaration, &slug, variants),
        };
        self.current_module = previous_module;
        self.resolving_types.remove(&key);
        let ty = result?;
        self.aggregate_types.insert(key, ty.clone());
        Ok(ty)
    }

    fn resolve_record(
        &mut self,
        declaration: &TypeDecl,
        slug: &str,
        fields: &[TypeField],
    ) -> Result<Type, Diagnostic> {
        if fields.is_empty() {
            return Err(Diagnostic::new(
                declaration.span,
                "records must have at least one field",
            ));
        }
        let readonly_fields = readonly_fields(fields);
        let fields = self.resolve_fields(fields, None)?;
        let contains_ptr = fields.iter().any(|(_, ty)| contains_ptr(ty));
        let contains_union = fields.iter().any(|(_, ty)| ty.contains_union());
        let abi_fields_valid = fields
            .iter()
            .all(|(_, ty)| extern_record_field_abi_type(ty));
        let layout = field_layout(&fields);
        Ok(Type::Record(Arc::new(RecordType {
            name: declaration.name.clone(),
            c_name: aggregate_c_name("record", slug, &declaration.name, &layout),
            fields,
            readonly_fields,
            contains_ptr,
            contains_union,
            abi_fields_valid,
        })))
    }

    fn resolve_union(
        &mut self,
        declaration: &TypeDecl,
        slug: &str,
        arms: &[Vec<TypeField>],
    ) -> Result<Type, Diagnostic> {
        let mut discriminant = None;
        let mut tags = BTreeSet::new();
        let mut variants = Vec::with_capacity(arms.len());
        for arm in arms {
            let mut tag_fields = arm.iter().filter_map(|field| match &field.ty {
                TypeFieldType::Tag(tag) => Some((field, tag)),
                TypeFieldType::Named(_) => None,
            });
            let (field, tag) = tag_fields.next().ok_or_else(|| {
                Diagnostic::new(
                    arm.first().map_or(declaration.span, |field| field.span),
                    "each union variant requires a string-literal discriminant field or a boolean-literal discriminant field",
                )
            })?;
            if let Some((extra, _)) = tag_fields.next() {
                return Err(Diagnostic::new(
                    extra.span,
                    "a union variant can have only one discriminant field",
                ));
            }
            let (name, first_tag) = discriminant.get_or_insert((&field.name, tag));
            if *name != &field.name {
                return Err(Diagnostic::new(
                    field.span,
                    format!("union variants must use the same discriminant field `{name}`"),
                ));
            }
            if std::mem::discriminant(*first_tag) != std::mem::discriminant(tag) {
                return Err(Diagnostic::new(
                    field.span,
                    "union variants must use the same discriminant type",
                ));
            }
            if !tags.insert(tag) {
                return Err(Diagnostic::new(
                    field.span,
                    format!("duplicate union tag `{tag}`"),
                ));
            }
            variants.push(UnionVariant {
                tag: tag.clone(),
                fields: self.resolve_fields(arm, Some(&field.name))?,
                readonly_fields: readonly_fields(arm),
            });
        }
        let discriminant = discriminant.expect("union has variants").0.clone();
        let mut layout = format!("{discriminant};");
        for variant in &variants {
            let tag = match &variant.tag {
                TagValue::String(value) => format!("{value:?}"),
                TagValue::Bool(value) => value.to_string(),
            };
            layout.push_str(&format!("{tag}{{{}}}", field_layout(&variant.fields)));
        }
        let contains_ptr = variants
            .iter()
            .any(|variant| variant.fields.iter().any(|(_, ty)| contains_ptr(ty)));
        Ok(Type::Union(Arc::new(UnionType {
            name: declaration.name.clone(),
            c_name: aggregate_c_name("union", slug, &declaration.name, &layout),
            discriminant,
            variants,
            contains_ptr,
        })))
    }

    fn resolve_fields(
        &mut self,
        declarations: &[TypeField],
        discriminant: Option<&str>,
    ) -> Result<Vec<(String, Type)>, Diagnostic> {
        let mut names = BTreeSet::new();
        let mut fields = Vec::new();
        for field in declarations {
            if !names.insert(&field.name) {
                return Err(Diagnostic::new(
                    field.span,
                    format!("duplicate field `{}`", field.name),
                ));
            }
            let ty = match &field.ty {
                TypeFieldType::Named(reference) => self.resolve_type(reference)?,
                TypeFieldType::Tag(_) if discriminant == Some(field.name.as_str()) => continue,
                TypeFieldType::Tag(tag) => {
                    let message = match tag {
                        TagValue::String(_) => {
                            "string-literal fields are only supported as union discriminants"
                        }
                        TagValue::Bool(_) => {
                            "boolean-literal fields are only supported as union discriminants"
                        }
                    };
                    return Err(Diagnostic::new(field.span, message));
                }
            };
            if matches!(
                ty,
                Type::Void | Type::Array(_, _) | Type::Slice(_) | Type::MutSlice(_)
            ) {
                return Err(Diagnostic::new(
                    field.span,
                    "fields require scalar, pointer, record or discriminated union types",
                ));
            }
            fields.push((field.name.clone(), ty));
        }
        Ok(fields)
    }

    fn collect_functions(&mut self) {
        let root_parent = self
            .unit
            .sources
            .get(self.unit.root)
            .and_then(|source| source.path.parent())
            .map(|path| path.to_path_buf());
        let mut c_names = HashMap::<String, Span>::new();

        for (module_id, module) in self.unit.modules.iter().enumerate() {
            self.current_module = module_id;
            let is_std_module = self.unit.std_module == Some(module_id);
            let in_library = self.unit.is_internal_library(module_id);
            let module_slug = if is_std_module {
                "std".to_owned()
            } else {
                module_slug(
                    module_id,
                    &self.unit.sources[module_id].path,
                    root_parent.as_deref(),
                )
            };
            let mut declaration_counts = HashMap::<&str, (usize, usize)>::new();
            for item in &module.items {
                if let Item::Function(decl) = item {
                    let (declarations, implementations) =
                        declaration_counts.entry(&decl.name).or_default();
                    *declarations += 1;
                    *implementations += usize::from(!decl.external);
                }
            }
            let mut module_signatures = HashMap::<(&str, String), Span>::new();
            for item in &module.items {
                let Item::Function(decl) = item else {
                    continue;
                };
                if self
                    .type_declarations
                    .contains_key(&(module_id, decl.name.clone()))
                {
                    self.diagnostics.push(Diagnostic::new(
                        decl.name_span,
                        "function name conflicts with a type declaration",
                    ));
                    continue;
                }
                let FunctionSignature {
                    params,
                    return_type,
                } = match self.resolve_signature(decl) {
                    Ok(signature) => signature,
                    Err(error) => {
                        self.diagnostics.push(error);
                        continue;
                    }
                };
                let (declarations, implementations) = declaration_counts[decl.name.as_str()];
                let overload = (declarations > 1).then(|| {
                    params
                        .iter()
                        .map(Type::abi_key)
                        .collect::<Vec<_>>()
                        .join("\0")
                });
                if let Some(key) = &overload
                    && let Some(previous) =
                        module_signatures.insert((&decl.name, key.clone()), decl.name_span)
                {
                    self.diagnostics.push(Diagnostic::new(
                        decl.name_span,
                        format!(
                            "duplicate overload `{}` (previously declared at {}:{}); overloads must differ in parameter types or count",
                            display_signature(&decl.name, &params), previous.line, previous.column
                        ),
                    ));
                    continue;
                }
                let callee = if decl.external {
                    let link_name = decl.link_name.clone().unwrap_or_else(|| decl.name.clone());
                    if link_name == "main" {
                        self.diagnostics.push(Diagnostic::new(
                            decl.name_span,
                            format!(
                                "external symbol `{}` is reserved by the generated native runtime",
                                link_name
                            ),
                        ));
                        continue;
                    }
                    if !self.check_extern_signature(decl, &params, &return_type) {
                        continue;
                    }
                    let extern_id = if let Some(existing_id) = self.find_extern(&link_name) {
                        let existing = &self.externs[existing_id];
                        if existing.params != params || existing.return_type != return_type {
                            self.diagnostics.push(Diagnostic::new(
                                decl.name_span,
                                format!(
                                    "external symbol `{link_name}` was declared with a different signature"
                                ),
                            ));
                            continue;
                        }
                        existing_id
                    } else {
                        let id = self.externs.len();
                        self.externs.push(ExternFunction {
                            name: decl.name.clone(),
                            link_name: link_name.clone(),
                            c_name: format!("xts_extern_{id}"),
                            params: params.clone(),
                            return_type: return_type.clone(),
                            span: decl.span,
                        });
                        id
                    };
                    Callee::Extern(extern_id)
                } else {
                    let mut c_name = format!(
                        "xts_{module_slug}_{}_{:016x}",
                        sanitize_identifier(&decl.name),
                        stable_hash(decl.name.as_bytes())
                    );
                    if implementations > 1
                        && let Some(key) = overload
                    {
                        c_name.push_str(&format!("_{:016x}", stable_hash(key.as_bytes())));
                    }
                    if let Some(previous) = c_names.insert(c_name.clone(), decl.name_span) {
                        self.diagnostics.push(Diagnostic::new(
                            decl.name_span,
                            format!(
                                "generated C symbol collision at {}:{}. Rename one of the functions.",
                                previous.line, previous.column
                            ),
                        ));
                        continue;
                    }
                    let id = self.functions.len();
                    self.functions.push(FunctionSeed {
                        id,
                        module_id,
                        name: decl.name.clone(),
                        c_name,
                        // The bundled module is visible to XTS callers within this compilation.
                        exported: decl.exported && !in_library,
                        decl: decl.clone(),
                        signature: FunctionSignature {
                            params,
                            return_type,
                        },
                    });
                    Callee::User(id)
                };
                let symbols = &mut self.module_symbols[module_id];
                symbols
                    .local_functions
                    .entry(decl.name.clone())
                    .or_default()
                    .push(callee);
                if decl.exported {
                    symbols
                        .exports
                        .entry(decl.name.clone())
                        .or_default()
                        .push(callee);
                }
            }
        }
    }

    fn resolve_signature(
        &mut self,
        declaration: &FunctionDecl,
    ) -> Result<FunctionSignature, Diagnostic> {
        let params = declaration
            .params
            .iter()
            .map(|param| self.resolve_type(&param.ty))
            .collect::<Result<Vec<_>, _>>()?;
        let return_type = self.resolve_type(&declaration.return_type)?;
        Ok(FunctionSignature {
            params,
            return_type,
        })
    }

    fn resolve_imports(&mut self) {
        for (module_id, module) in self.unit.modules.iter().enumerate() {
            for item in &module.items {
                let Item::Import(import) = item else {
                    continue;
                };
                let target = import.target.expect("loader resolved the import");
                for imported in import.bindings.names() {
                    if self
                        .type_declarations
                        .contains_key(&(module_id, imported.name.clone()))
                        || self.module_symbols[module_id]
                            .local_functions
                            .contains_key(&imported.name)
                    {
                        self.diagnostics.push(Diagnostic::new(
                            imported.span,
                            format!(
                                "import `{}` conflicts with a local declaration",
                                imported.name
                            ),
                        ));
                        continue;
                    }
                    if matches!(&import.bindings, ImportBindings::Namespace(_)) {
                        self.module_symbols[module_id]
                            .namespaces
                            .insert(imported.name.clone(), target);
                    } else if let Some(callees) = self.module_symbols[target]
                        .exports
                        .get(&imported.name)
                        .cloned()
                    {
                        self.module_symbols[module_id]
                            .imports
                            .insert(imported.name.clone(), callees);
                    } else if !self
                        .type_declarations
                        .get(&(target, imported.name.clone()))
                        .is_some_and(|record| record.exported)
                    {
                        let type_exists = self
                            .type_declarations
                            .contains_key(&(target, imported.name.clone()));
                        let message = if type_exists {
                            format!(
                                "module `{}` declares type `{}` but does not export it",
                                import.module, imported.name
                            )
                        } else {
                            format!(
                                "module `{}` does not export `{}`",
                                import.module, imported.name
                            )
                        };
                        self.diagnostics
                            .push(Diagnostic::new(imported.span, message));
                    }
                }
            }
        }
    }

    fn find_entry(&mut self, required: bool) -> Option<FunctionId> {
        let root_symbols = &self.module_symbols[self.unit.root];
        let mut implementations = root_symbols
            .local_functions
            .get("main")
            .into_iter()
            .flatten()
            .filter_map(|callee| match callee {
                Callee::User(id) => Some(*id),
                _ => None,
            });
        let Some(first) = implementations.next() else {
            if required {
                self.diagnostics.push(Diagnostic::global(format!(
                    "entry module `{}` must declare `fn main(): i32`",
                    self.unit.sources[self.unit.root].display_path()
                )));
            }
            return None;
        };
        let id = std::iter::once(first)
            .chain(implementations)
            .find(|id| self.functions[*id].signature.params.is_empty())
            .unwrap_or(first);
        let signature = &self.functions[id].signature;
        if !signature.params.is_empty() || !matches!(signature.return_type, Type::I32 | Type::Void)
        {
            if required {
                self.diagnostics.push(Diagnostic::new(
                    self.functions[id].decl.name_span,
                    "`main` must take no parameters and return `i32` or `void`",
                ));
            }
            return None;
        }
        Some(id)
    }

    fn call_signature(&self, callee: Callee) -> (&[Type], &Type) {
        match callee {
            Callee::User(id) => {
                let signature = &self.functions[id].signature;
                (&signature.params, &signature.return_type)
            }
            Callee::Extern(id) => {
                let function = &self.externs[id];
                (&function.params, &function.return_type)
            }
            Callee::Intrinsic(_) => unreachable!("intrinsics have separate signatures"),
        }
    }

    fn check_function(&mut self, seed: &FunctionSeed) -> Result<Function, Vec<Diagnostic>> {
        self.current_module = seed.module_id;
        self.push_scope();
        let mut params = Vec::new();
        for (param, ty) in seed.decl.params.iter().zip(&seed.signature.params) {
            if matches!(ty, Type::Void | Type::Array(_, _)) {
                return Err(vec![Diagnostic::new(
                    param.span,
                    format!(
                        "parameter `{}` cannot have type `{}`; pass fixed arrays as `Slice<T>`",
                        param.name,
                        ty.display_name()
                    ),
                )]);
            }
            self.collect_slice_type(ty);
            let local = self.next_local;
            self.next_local += 1;
            if !self.bind(param.name.clone(), local, ty.clone(), false) {
                return Err(vec![Diagnostic::new(
                    param.span,
                    format!("duplicate parameter `{}`", param.name),
                )]);
            }
            params.push(Parameter {
                local,
                name: param.name.clone(),
                ty: ty.clone(),
            });
        }
        self.collect_slice_type(&seed.signature.return_type);
        if matches!(
            seed.signature.return_type,
            Type::Array(_, _) | Type::Slice(_) | Type::MutSlice(_)
        ) {
            return Err(vec![Diagnostic::new(
                seed.decl.return_type.span,
                format!(
                    "function `{}` cannot return `{}` in the first native slice; return a scalar or write into a caller-provided buffer",
                    seed.name,
                    seed.signature.return_type.display_name()
                ),
            )]);
        }
        let body = seed.decl.body.as_ref().ok_or_else(|| {
            vec![Diagnostic::new(
                seed.decl.span,
                "native function is missing a body",
            )]
        })?;
        let block_result = self.check_block(body, false, &seed.signature.return_type)?;
        self.pop_scope();
        if seed.signature.return_type != Type::Void && !block_result.always_exits {
            return Err(vec![Diagnostic::new(
                body.span,
                format!(
                    "function `{}` can reach the end without returning `{}`",
                    seed.name,
                    seed.signature.return_type.display_name()
                ),
            )]);
        }
        Ok(Function {
            id: seed.id,
            name: seed.name.clone(),
            c_name: seed.c_name.clone(),
            exported: seed.exported,
            in_library: self.unit.is_internal_library(seed.module_id),
            params,
            return_type: seed.signature.return_type.clone(),
            body: block_result.block,
            span: seed.decl.span,
        })
    }

    fn check_block(
        &mut self,
        block: &AstBlock,
        create_scope: bool,
        return_type: &Type,
    ) -> Result<BlockResult, Vec<Diagnostic>> {
        if create_scope {
            self.push_scope();
        }
        let outer_facts = self.narrowed.clone();
        let mut statements = Vec::new();
        let mut always_exits = false;
        let mut diagnostics = Vec::new();
        for statement in &block.statements {
            match self.check_statement(statement, return_type) {
                Ok(typed) => {
                    if statement_exits_block(&typed) {
                        always_exits = true;
                    } else if let StmtKind::If {
                        condition,
                        then_branch,
                        else_branch,
                    } = &typed.kind
                    {
                        if statement_exits_block(then_branch) {
                            self.apply_condition(condition, false);
                        } else if else_branch.as_deref().is_some_and(statement_exits_block) {
                            self.apply_condition(condition, true);
                        }
                    }
                    statements.push(typed);
                }
                Err(error) => diagnostics.push(error),
            }
        }
        if create_scope {
            self.pop_scope();
        }
        self.narrowed = outer_facts;
        if diagnostics.is_empty() {
            Ok(BlockResult {
                block: Block {
                    statements,
                    span: block.span,
                },
                always_exits,
            })
        } else {
            Err(diagnostics)
        }
    }

    fn check_statement(
        &mut self,
        statement: &AstStmt,
        return_type: &Type,
    ) -> Result<Stmt, Diagnostic> {
        let kind = match &statement.kind {
            AstStmtKind::VarDecl(declaration) => {
                return self.check_var_decl(declaration, statement.span);
            }
            AstStmtKind::Return(value) => {
                let value = match value {
                    Some(value) => Some(self.check_expr(value, Some(return_type))?),
                    None => None,
                };
                if *return_type != Type::Void && value.is_none() {
                    return Err(Diagnostic::new(
                        statement.span,
                        format!(
                            "expected a return value of type `{}`",
                            return_type.display_name()
                        ),
                    ));
                }
                if *return_type == Type::Void && value.is_some() {
                    return Err(Diagnostic::new(
                        statement.span,
                        "a void function cannot return a value",
                    ));
                }
                StmtKind::Return(value)
            }
            AstStmtKind::Break => {
                self.require_loop(statement.span, "break")?;
                StmtKind::Break
            }
            AstStmtKind::Continue => {
                self.require_loop(statement.span, "continue")?;
                StmtKind::Continue
            }
            AstStmtKind::If {
                condition,
                then_branch,
                else_branch,
            } => {
                let condition = self.check_bool(condition)?;
                let then_branch = Box::new(self.with_condition(&condition, true, |checker| {
                    checker.check_branch(then_branch, return_type)
                })?);
                let else_branch = match else_branch {
                    Some(branch) => Some(Box::new(self.with_condition(
                        &condition,
                        false,
                        |checker| checker.check_branch(branch, return_type),
                    )?)),
                    None => None,
                };
                StmtKind::If {
                    condition,
                    then_branch,
                    else_branch,
                }
            }
            AstStmtKind::Switch { selector, arms } => {
                self.check_switch(selector, arms, statement.span, return_type)?
            }
            AstStmtKind::While { condition, body } => {
                let condition = self.check_bool(condition)?;
                let body = self.with_condition(&condition, true, |checker| {
                    checker.check_loop_body(body, return_type)
                })?;
                StmtKind::While { condition, body }
            }
            AstStmtKind::For {
                init,
                condition,
                update,
                body,
            } => {
                self.push_scope();
                let checked = (|| {
                    let init = init
                        .as_deref()
                        .map(|init| self.check_statement(init, return_type).map(Box::new))
                        .transpose()?;
                    let condition = condition
                        .as_ref()
                        .map(|condition| self.check_bool(condition))
                        .transpose()?;
                    let update = update
                        .as_deref()
                        .map(|update| self.check_statement(update, return_type).map(Box::new))
                        .transpose()?;
                    let body = match &condition {
                        Some(condition) => self.with_condition(condition, true, |checker| {
                            checker.check_loop_body(body, return_type)
                        }),
                        None => self.check_loop_body(body, return_type),
                    }?;
                    Ok::<_, Diagnostic>(StmtKind::For {
                        init,
                        condition,
                        update,
                        body,
                    })
                })();
                self.pop_scope();
                checked?
            }
            AstStmtKind::Block(block) => {
                let block = self
                    .check_block(block, true, return_type)
                    .map_err(first_diagnostic)?;
                StmtKind::Block(block.block)
            }
            AstStmtKind::Unsafe(block) => {
                self.unsafe_depth += 1;
                let checked = self.check_block(block, true, return_type);
                self.unsafe_depth -= 1;
                StmtKind::Unsafe(checked.map_err(first_diagnostic)?.block)
            }
            AstStmtKind::Expr(expression) => StmtKind::Expr(self.check_expr(expression, None)?),
            AstStmtKind::Assign { target, value } => {
                let target = self.check_lvalue(target)?;
                let target_type = lvalue_type(&target).clone();
                if matches!(target_type, Type::Slice(_) | Type::MutSlice(_)) {
                    return Err(Diagnostic::new(
                        statement.span,
                        "slice bindings cannot be reassigned in the first native slice",
                    ));
                }
                if matches!(target_type, Type::Array(_, _)) {
                    return Err(Diagnostic::new(
                        statement.span,
                        "fixed arrays must be copied element by element",
                    ));
                }
                let value = self.check_expr(value, Some(&target_type))?;
                StmtKind::Assign { target, value }
            }
            AstStmtKind::IncDec { target, delta } => {
                let target = self.check_lvalue(target)?;
                let ty = lvalue_type(&target);
                if !ty.is_integer() {
                    return Err(Diagnostic::new(
                        statement.span,
                        "increment and decrement require an integer target",
                    ));
                }
                StmtKind::IncDec {
                    target,
                    delta: *delta,
                }
            }
        };
        Ok(Stmt {
            kind,
            span: statement.span,
        })
    }

    fn check_switch(
        &mut self,
        selector: &AstExpr,
        arms: &[crate::ast::SwitchArm],
        span: Span,
        return_type: &Type,
    ) -> Result<StmtKind, Diagnostic> {
        let (selector, local, union) = self.check_switch_selector(selector)?;
        let mut default_span = None;
        let mut seen = BTreeSet::new();
        let mut variants = Vec::with_capacity(arms.len());

        for (index, arm) in arms.iter().enumerate() {
            let variant = match &arm.label {
                Some(label) => {
                    let tag = TagValue::from_literal(&label.kind)
                        .filter(|tag| tag_type(tag) == union.discriminant_type());
                    let Some(tag) = tag else {
                        let message = if union.discriminant_type() == Type::Bool {
                            "switch case labels must be boolean literals"
                        } else {
                            "switch case labels must be string literals"
                        };
                        return Err(
                            Diagnostic::new(label.span, message).with_code("invalid_switch_case")
                        );
                    };
                    let variant = union_variant_index(&union, &tag, label.span)?;
                    if !seen.insert(variant) {
                        return Err(Diagnostic::new(label.span, "duplicate switch case label")
                            .with_code("duplicate_switch_case"));
                    }
                    Some(variant)
                }
                None => {
                    if default_span.is_some() || index + 1 != arms.len() {
                        return Err(Diagnostic::new(
                            arm.span,
                            "switch may have only one default and it must be last",
                        )
                        .with_code("invalid_switch_default"));
                    }
                    default_span = Some(arm.span);
                    None
                }
            };
            variants.push(variant);
        }

        if default_span.is_none() && seen.len() != union.variants.len() {
            return Err(Diagnostic::new(
                span,
                "switch must cover every discriminated-union variant or use a default",
            )
            .with_code("non_exhaustive_switch"));
        }
        if let Some(default_span) = default_span
            && seen.len() == union.variants.len()
        {
            return Err(Diagnostic::new(
                default_span,
                "switch default is unreachable because every variant is covered",
            )
            .with_code("unreachable_switch_default"));
        }

        let default_variants = (0..union.variants.len())
            .filter(|variant| !seen.contains(variant))
            .collect::<Vec<_>>();
        let mut checked_arms = Vec::with_capacity(arms.len());
        let mut all_arms_exit = true;
        for (arm, variant) in arms.iter().zip(variants) {
            let narrowing =
                variant.map_or_else(|| default_variants.clone(), |variant| vec![variant]);
            let previous_narrowing = self.narrowed.clone();
            let previous_loop = std::mem::replace(&mut self.in_loop, false);
            self.narrowed.insert(local, narrowing);
            let result = self.check_block(&arm.body, true, return_type);
            self.narrowed = previous_narrowing;
            self.in_loop = previous_loop;
            let result = result.map_err(first_diagnostic)?;
            all_arms_exit &= result.always_exits;
            checked_arms.push(SwitchArm {
                variant,
                body: result.block,
                span: arm.span,
            });
        }

        let exhaustive = default_span.is_some() || seen.len() == union.variants.len();
        let always_exits = exhaustive && all_arms_exit;
        Ok(StmtKind::Switch {
            selector,
            arms: checked_arms,
            always_exits,
        })
    }

    fn check_switch_selector(
        &mut self,
        selector: &AstExpr,
    ) -> Result<(Expr, LocalId, Arc<UnionType>), Diagnostic> {
        let invalid = || {
            Diagnostic::new(
                selector.span,
                "switch selector must be a discriminant field of an immutable union local or parameter",
            )
            .with_code("invalid_switch_selector")
        };
        let AstExprKind::Member { base, name, .. } = &selector.kind else {
            return Err(invalid());
        };
        if !matches!(base.kind, AstExprKind::Ident(_)) {
            return Err(invalid());
        }
        let base = self.check_expr(base, None)?;
        let (ExprKind::Local(local), Type::Union(union)) = (&base.kind, &base.ty) else {
            return Err(invalid());
        };
        let local = *local;
        let union = union.clone();
        if self
            .lookup_local(local)
            .is_none_or(|binding| binding.mutable)
            || *name != union.discriminant
        {
            return Err(invalid());
        }
        Ok((
            Expr {
                kind: ExprKind::UnionTag(Box::new(base)),
                ty: union.discriminant_type(),
                span: selector.span,
            },
            local,
            union,
        ))
    }

    fn check_loop_body(&mut self, body: &AstStmt, return_type: &Type) -> Result<Block, Diagnostic> {
        let outer_loop = std::mem::replace(&mut self.in_loop, true);
        let result = match &body.kind {
            AstStmtKind::Block(block) => self
                .check_block(block, true, return_type)
                .map(|result| result.block)
                .map_err(first_diagnostic),
            _ => {
                self.push_scope();
                let statement = self.check_statement(body, return_type);
                self.pop_scope();
                statement.map(|statement| Block {
                    statements: vec![statement],
                    span: body.span,
                })
            }
        };
        self.in_loop = outer_loop;
        result
    }

    fn require_loop(&self, span: Span, word: &str) -> Result<(), Diagnostic> {
        if self.in_loop {
            Ok(())
        } else {
            Err(Diagnostic::new(
                span,
                format!("`{word}` is only allowed inside a loop"),
            ))
        }
    }

    fn check_branch(&mut self, branch: &AstStmt, return_type: &Type) -> Result<Stmt, Diagnostic> {
        self.push_scope();
        let result = self.check_statement(branch, return_type);
        self.pop_scope();
        result
    }

    fn with_condition<T>(
        &mut self,
        condition: &Expr,
        truth: bool,
        check: impl FnOnce(&mut Self) -> T,
    ) -> T {
        let previous = self.narrowed.clone();
        self.apply_condition(condition, truth);
        let result = check(self);
        self.narrowed = previous;
        result
    }

    fn apply_condition(&mut self, condition: &Expr, truth: bool) {
        match &condition.kind {
            ExprKind::UnionTagTest {
                base,
                variant,
                negated,
            } => {
                let (ExprKind::Local(local), Type::Union(union)) = (&base.kind, &base.ty) else {
                    return;
                };
                if self
                    .lookup_local(*local)
                    .is_some_and(|binding| !binding.mutable)
                {
                    let variants = self
                        .narrowed
                        .entry(*local)
                        .or_insert_with(|| (0..union.variants.len()).collect());
                    variants.retain(|index| (*index == *variant) == (truth != *negated));
                }
            }
            ExprKind::Unary {
                op: UnaryOp::Not,
                operand,
            } => self.apply_condition(operand, !truth),
            ExprKind::Binary { op, left, right }
                if (*op == BinaryOp::LogicalAnd && truth)
                    || (*op == BinaryOp::LogicalOr && !truth) =>
            {
                self.apply_condition(left, truth);
                self.apply_condition(right, truth);
            }
            _ => {}
        }
    }

    fn check_var_decl(&mut self, declaration: &VarDecl, span: Span) -> Result<Stmt, Diagnostic> {
        let ty = match &declaration.ty {
            Some(ty) => Some(self.resolve_type(ty)?),
            None => None,
        };
        let init = match &declaration.init {
            Some(init) => Some(self.check_expr(init, ty.as_ref())?),
            None => None,
        };
        let ty = match (ty, &init) {
            (Some(ty), _) => ty,
            (None, Some(init)) => init.ty.clone(),
            (None, None) => {
                return Err(Diagnostic::new(
                    declaration.name_span,
                    format!(
                        "variable `{}` needs a type annotation or initializer",
                        declaration.name
                    ),
                ));
            }
        };
        if matches!(ty, Type::Array(_, _))
            && !matches!(
                init.as_ref().map(|expr| &expr.kind),
                None | Some(ExprKind::ArrayLiteral(_))
            )
        {
            return Err(Diagnostic::new(
                declaration.name_span,
                "fixed arrays must be initialized from an array literal",
            ));
        }
        if ty == Type::Void {
            return Err(Diagnostic::new(
                declaration.name_span,
                "variables cannot have type `void`",
            ));
        }
        if matches!(
            ty,
            Type::Slice(_) | Type::MutSlice(_) | Type::Ptr(_) | Type::Record(_) | Type::Union(_)
        ) && init.is_none()
        {
            return Err(Diagnostic::new(
                declaration.name_span,
                format!("borrowed value `{}` must be initialized", ty.display_name()),
            ));
        }
        if !declaration.mutable && init.is_none() {
            return Err(Diagnostic::new(
                declaration.name_span,
                "a `const` declaration must be initialized",
            ));
        }
        self.collect_slice_type(&ty);
        let local = self.next_local;
        self.next_local += 1;
        if !self.bind(
            declaration.name.clone(),
            local,
            ty.clone(),
            declaration.mutable,
        ) {
            return Err(Diagnostic::new(
                declaration.name_span,
                format!(
                    "duplicate variable `{}` in the same scope",
                    declaration.name
                ),
            ));
        }
        Ok(Stmt {
            kind: StmtKind::Let {
                local,
                name: declaration.name.clone(),
                name_span: declaration.name_span,
                ty,
                init,
                mutable: declaration.mutable,
                inferred: declaration.ty.is_none(),
            },
            span,
        })
    }

    fn check_bool(&mut self, expression: &AstExpr) -> Result<Expr, Diagnostic> {
        let result = self.check_expr(expression, Some(&Type::Bool))?;
        if result.ty != Type::Bool {
            return Err(Diagnostic::new(
                expression.span,
                format!("expected `boolean`, found `{}`", result.ty.display_name()),
            ));
        }
        Ok(result)
    }

    fn check_expr(
        &mut self,
        expression: &AstExpr,
        expected: Option<&Type>,
    ) -> Result<Expr, Diagnostic> {
        let typed = match &expression.kind {
            AstExprKind::Number(value) => Expr {
                kind: ExprKind::Number(*value),
                ty: Type::Number,
                span: expression.span,
            },
            AstExprKind::String(value) => Expr {
                kind: ExprKind::String(value.encode_utf16().collect()),
                ty: Type::String,
                span: expression.span,
            },
            AstExprKind::Template(parts) => {
                let parts = parts
                    .iter()
                    .map(|part| self.check_expr(part, None))
                    .collect::<Result<Vec<_>, _>>()?;
                self.check_string_concat(parts, expression.span)?
            }
            AstExprKind::Bool(value) => Expr {
                kind: ExprKind::Bool(*value),
                ty: Type::Bool,
                span: expression.span,
            },
            AstExprKind::Ident(name) => {
                let Some(binding) = self.lookup(name).cloned() else {
                    return Err(Diagnostic::new(
                        expression.span,
                        format!("unknown value `{name}`"),
                    ));
                };
                self.collect_slice_type(&binding.ty);
                Expr {
                    kind: ExprKind::Local(binding.id),
                    ty: binding.ty,
                    span: expression.span,
                }
            }
            AstExprKind::Array(elements) => {
                self.check_array_literal(elements, expression.span, expected)?
            }
            AstExprKind::Record(fields) => {
                self.check_object_literal(fields, expression.span, expected)?
            }
            AstExprKind::Cast { value, ty } => {
                let value = self.check_expr(value, None)?;
                let ty = self.resolve_type(ty)?;
                if matches!((&value.ty, &ty), (Type::Ptr(_), Type::Ptr(_))) {
                    self.require_unsafe(expression.span, "casting a raw pointer".to_owned())?;
                } else if !value.ty.is_numeric() || !(ty.is_integer() || ty == Type::Number) {
                    return Err(Diagnostic::new(
                        expression.span,
                        "`as` supports checked exact numeric conversions and unsafe pointer conversions",
                    ));
                }
                Expr {
                    kind: ExprKind::Cast(Box::new(value)),
                    ty,
                    span: expression.span,
                }
            }
            AstExprKind::Unary { op, operand } => {
                let operand = self.check_expr(operand, None)?;
                match op {
                    UnaryOp::Negate => {
                        if let ExprKind::Number(value) = operand.kind {
                            Expr {
                                kind: ExprKind::Number(-value),
                                ty: Type::Number,
                                span: expression.span,
                            }
                        } else if !operand.ty.is_numeric() {
                            return Err(Diagnostic::new(
                                expression.span,
                                format!(
                                    "unary `-` requires a numeric operand, found `{}`",
                                    operand.ty.display_name()
                                ),
                            ));
                        } else {
                            Expr {
                                ty: operand.ty.clone(),
                                kind: ExprKind::Unary {
                                    op: *op,
                                    operand: Box::new(operand),
                                },
                                span: expression.span,
                            }
                        }
                    }
                    UnaryOp::Not => {
                        if operand.ty != Type::Bool {
                            return Err(Diagnostic::new(
                                expression.span,
                                format!(
                                    "unary `!` requires `boolean`, found `{}`",
                                    operand.ty.display_name()
                                ),
                            ));
                        }
                        Expr {
                            ty: Type::Bool,
                            kind: ExprKind::Unary {
                                op: *op,
                                operand: Box::new(operand),
                            },
                            span: expression.span,
                        }
                    }
                    UnaryOp::BitNot => {
                        if !operand.ty.is_integer() {
                            return Err(Diagnostic::new(
                                expression.span,
                                format!(
                                    "unary `~` requires an integer operand, found `{}`",
                                    operand.ty.display_name()
                                ),
                            ));
                        }
                        let ty = operand.ty.clone();
                        Expr {
                            ty,
                            kind: ExprKind::Unary {
                                op: *op,
                                operand: Box::new(operand),
                            },
                            span: expression.span,
                        }
                    }
                }
            }
            AstExprKind::Binary { op, left, right } => {
                self.check_binary(*op, left, right, expression.span)?
            }
            AstExprKind::Call { callee, args } => self.check_call(callee, args, expression.span)?,
            AstExprKind::Index { base, index } => {
                let base_expr = self.check_expr(base, None)?;
                let ExprKind::Local(base_local) = base_expr.kind else {
                    return Err(Diagnostic::new(
                        base.span,
                        "the native subset indexes local arrays and slices only",
                    ));
                };
                let Some(element_type) = base_expr.ty.slice_element().cloned() else {
                    return Err(Diagnostic::new(
                        base.span,
                        format!("type `{}` cannot be indexed", base_expr.ty.display_name()),
                    ));
                };
                self.collect_slice_type(&base_expr.ty);
                let index = self.check_index_expr(index)?;
                check_static_array_index(&base_expr.ty, &index, expression.span)?;
                Expr {
                    kind: ExprKind::Index {
                        base: base_local,
                        base_type: base_expr.ty,
                        index: Box::new(index),
                        element_type: element_type.clone(),
                    },
                    ty: element_type,
                    span: expression.span,
                }
            }
            AstExprKind::Member {
                base,
                name,
                name_span,
            } => {
                let base_expr = self.check_expr(base, None)?;
                if matches!(base_expr.ty, Type::Union(_)) {
                    let typed =
                        self.check_union_member(base_expr, name, *name_span, expression.span)?;
                    return match expected {
                        Some(expected) => self.coerce(typed, expected, expression.span),
                        None => Ok(typed),
                    };
                }
                if let Type::Record(record) = &base_expr.ty {
                    let ty = record
                        .fields
                        .iter()
                        .find(|(field, _)| field == name)
                        .map(|(_, ty)| ty.clone())
                        .ok_or_else(|| {
                            Diagnostic::new(
                                *name_span,
                                format!("record `{}` has no field `{name}`", record.name),
                            )
                        })?;
                    let typed = Expr {
                        kind: ExprKind::Field {
                            base: Box::new(base_expr),
                            name: name.clone(),
                            variant: None,
                        },
                        ty,
                        span: expression.span,
                    };
                    return match expected {
                        Some(expected) => self.coerce(typed, expected, expression.span),
                        None => Ok(typed),
                    };
                }
                if name != "length" {
                    return Err(Diagnostic::new(
                        *name_span,
                        format!("unsupported member `.{name}` in the native subset"),
                    ));
                }
                if !matches!(
                    base_expr.ty,
                    Type::Array(_, _) | Type::Slice(_) | Type::MutSlice(_) | Type::String
                ) {
                    return Err(Diagnostic::new(
                        base.span,
                        format!(
                            "type `{}` has no supported `.length`",
                            base_expr.ty.display_name()
                        ),
                    ));
                }
                if base_expr.ty != Type::String && !matches!(base_expr.kind, ExprKind::Local(_)) {
                    return Err(Diagnostic::new(
                        base.span,
                        "`.length` requires an array or slice local, or a string expression",
                    ));
                }
                Expr {
                    kind: ExprKind::Length {
                        base: Box::new(base_expr),
                    },
                    ty: Type::Usize,
                    span: expression.span,
                }
            }
        };
        match expected {
            Some(expected) => self.coerce(typed, expected, expression.span),
            None => Ok(typed),
        }
    }

    fn check_to_string(&mut self, value: Expr, span: Span) -> Result<Expr, Diagnostic> {
        check_string_convertible(&value)?;
        let kind = if value.ty == Type::String {
            value.kind
        } else {
            ExprKind::ToString(Box::new(value))
        };
        Ok(Expr {
            kind,
            ty: Type::String,
            span,
        })
    }

    fn check_string_concat(
        &mut self,
        mut parts: Vec<Expr>,
        span: Span,
    ) -> Result<Expr, Diagnostic> {
        if parts.len() == 1 {
            return self.check_to_string(parts.pop().unwrap(), span);
        }
        for part in &parts {
            check_string_convertible(part)?;
        }
        let kind = if parts
            .iter()
            .all(|part| matches!(part.kind, ExprKind::String(_)))
        {
            let mut result = Vec::new();
            for part in parts {
                if let ExprKind::String(mut units) = part.kind {
                    result.append(&mut units);
                }
            }
            ExprKind::String(result)
        } else {
            ExprKind::StringConcat(parts)
        };
        Ok(Expr {
            kind,
            ty: Type::String,
            span,
        })
    }

    fn check_union_member(
        &self,
        base: Expr,
        name: &str,
        name_span: Span,
        span: Span,
    ) -> Result<Expr, Diagnostic> {
        let Type::Union(union) = &base.ty else {
            unreachable!()
        };
        if name == union.discriminant {
            if union.discriminant_type() == Type::Bool {
                let variant = union_variant_index(union, &TagValue::Bool(true), span)?;
                return Ok(Expr {
                    kind: ExprKind::UnionTagTest {
                        base: Box::new(base),
                        variant,
                        negated: false,
                    },
                    ty: Type::Bool,
                    span,
                });
            }
            return Ok(Expr {
                kind: ExprKind::UnionTag(Box::new(base)),
                ty: Type::String,
                span,
            });
        }
        let variant = match &base.kind {
            ExprKind::Local(local) => self.narrowed.get(local).map(Vec::as_slice),
            _ => None,
        };
        let Some([index]) = variant else {
            return Err(Diagnostic::new(
                name_span,
                format!(
                    "access to `{name}` requires narrowing an immutable `{}` binding with `.{}`",
                    union.name, union.discriminant
                ),
            ));
        };
        let variant = &union.variants[*index];
        let ty = variant
            .fields
            .iter()
            .find(|(field, _)| field == name)
            .map(|(_, ty)| ty.clone())
            .ok_or_else(|| {
                Diagnostic::new(
                    name_span,
                    format!(
                        "variant `{}` of `{}` has no field `{name}`",
                        variant.tag, union.name
                    ),
                )
            })?;
        Ok(Expr {
            kind: ExprKind::Field {
                base: Box::new(base),
                name: name.to_owned(),
                variant: Some(*index),
            },
            ty,
            span,
        })
    }

    fn check_object_literal(
        &mut self,
        fields: &[(String, AstExpr)],
        span: Span,
        expected: Option<&Type>,
    ) -> Result<Expr, Diagnostic> {
        let (ty, type_name, layout, tag) = match expected {
            Some(ty @ Type::Record(record)) => (ty, &record.name, &record.fields, None),
            Some(ty @ Type::Union(union)) => {
                let discriminant = &union.discriminant;
                let (_, expression) = fields
                    .iter()
                    .find(|(name, _)| name == discriminant)
                    .ok_or_else(|| {
                        Diagnostic::new(
                            span,
                            format!("missing discriminant `{discriminant}` in `{}`", union.name),
                        )
                    })?;
                let value = TagValue::from_literal(&expression.kind)
                    .filter(|tag| tag_type(tag) == union.discriminant_type());
                let Some(value) = value else {
                    let literal = if union.discriminant_type() == Type::Bool {
                        "a boolean literal"
                    } else {
                        "a string literal"
                    };
                    return Err(Diagnostic::new(
                        expression.span,
                        format!("union discriminant `{discriminant}` requires {literal}"),
                    ));
                };
                let index = union_variant_index(union, &value, expression.span)?;
                (
                    ty,
                    &union.name,
                    &union.variants[index].fields,
                    Some((discriminant, index)),
                )
            }
            _ => {
                return Err(Diagnostic::new(
                    span,
                    "record literals require a named record type context or discriminated union type context",
                ));
            }
        };
        let mut names = BTreeSet::new();
        let mut values = Vec::new();
        // Preserve literal order for side effects, independently of layout order.
        for (name, expression) in fields {
            if !names.insert(name) {
                return Err(Diagnostic::new(
                    expression.span,
                    format!("duplicate field `{name}`"),
                ));
            }
            if tag.is_some_and(|(discriminant, _)| name == discriminant) {
                continue;
            }
            let ty = layout
                .iter()
                .find(|(field, _)| field == name)
                .map(|(_, ty)| ty)
                .ok_or_else(|| {
                    Diagnostic::new(
                        expression.span,
                        format!("unknown field `{name}` in `{type_name}`"),
                    )
                })?;
            values.push((name.clone(), self.check_expr(expression, Some(ty))?));
        }
        for (name, _) in layout {
            if !names.contains(name) {
                return Err(Diagnostic::new(
                    span,
                    format!("missing field `{name}` in `{type_name}`"),
                ));
            }
        }
        Ok(Expr {
            kind: match tag {
                Some((_, variant)) => ExprKind::UnionLiteral {
                    variant,
                    fields: values,
                },
                None => ExprKind::RecordLiteral(values),
            },
            ty: ty.clone(),
            span,
        })
    }

    fn check_array_literal(
        &mut self,
        elements: &[AstExpr],
        span: Span,
        expected: Option<&Type>,
    ) -> Result<Expr, Diagnostic> {
        let (element_type, length) = match expected {
            Some(Type::Array(element_type, length)) => {
                if elements.len() != *length {
                    return Err(Diagnostic::new(
                        span,
                        format!(
                            "array literal has {} elements but `{}` requires {length}",
                            elements.len(),
                            expected.unwrap().display_name()
                        ),
                    ));
                }
                ((**element_type).clone(), *length)
            }
            Some(other) => {
                return Err(Diagnostic::new(
                    span,
                    format!(
                        "array literal requires a fixed `Array<T, N>` context, found `{}`",
                        other.display_name()
                    ),
                ));
            }
            None => {
                if elements.is_empty() {
                    return Err(Diagnostic::new(
                        span,
                        "empty array literals require an explicit `Array<T, N>` type",
                    ));
                }
                let first = self.check_expr(&elements[0], None)?;
                (first.ty.clone(), elements.len())
            }
        };
        if !element_type.is_primitive() {
            return Err(Diagnostic::new(
                span,
                format!(
                    "arrays of `{}` are not supported in the first native slice",
                    element_type.display_name()
                ),
            ));
        }
        let mut typed_elements = Vec::with_capacity(elements.len());
        for element in elements {
            typed_elements.push(self.check_expr(element, Some(&element_type))?);
        }
        Ok(Expr {
            kind: ExprKind::ArrayLiteral(typed_elements),
            ty: Type::Array(Box::new(element_type), length),
            span,
        })
    }

    fn check_binary(
        &mut self,
        op: BinaryOp,
        left: &AstExpr,
        right: &AstExpr,
        span: Span,
    ) -> Result<Expr, Diagnostic> {
        let mut left = self.check_expr(left, None)?;
        let mut right = match op {
            BinaryOp::LogicalAnd | BinaryOp::LogicalOr => {
                self.with_condition(&left, op == BinaryOp::LogicalAnd, |checker| {
                    checker.check_expr(right, None)
                })?
            }
            _ => self.check_expr(right, None)?,
        };
        if op == BinaryOp::Add && (left.ty == Type::String || right.ty == Type::String) {
            return self.check_string_concat(vec![left, right], span);
        }
        let result_type = match op {
            BinaryOp::LogicalAnd | BinaryOp::LogicalOr => {
                let left_span = left.span;
                let right_span = right.span;
                left = self.coerce(left, &Type::Bool, left_span)?;
                right = self.coerce(right, &Type::Bool, right_span)?;
                Type::Bool
            }
            BinaryOp::Equal | BinaryOp::NotEqual => {
                if let Some((test_on_left, literal)) = match (&left.kind, &right.kind) {
                    (ExprKind::UnionTagTest { .. }, ExprKind::Bool(value)) => Some((true, *value)),
                    (ExprKind::Bool(value), ExprKind::UnionTagTest { .. }) => Some((false, *value)),
                    _ => None,
                } {
                    let test = if test_on_left { left.kind } else { right.kind };
                    let ExprKind::UnionTagTest {
                        base,
                        variant,
                        negated,
                    } = test
                    else {
                        unreachable!()
                    };
                    return Ok(Expr {
                        kind: ExprKind::UnionTagTest {
                            base,
                            variant,
                            negated: negated ^ !literal ^ (op == BinaryOp::NotEqual),
                        },
                        ty: Type::Bool,
                        span,
                    });
                }
                let tag_comparison = match (&left.kind, &right.kind) {
                    (ExprKind::UnionTag(base), ExprKind::String(tag))
                    | (ExprKind::String(tag), ExprKind::UnionTag(base)) => Some((base, tag)),
                    _ => None,
                };
                if let Some((base, tag)) = tag_comparison {
                    let Type::Union(union) = &base.ty else {
                        unreachable!()
                    };
                    let value = TagValue::String(String::from_utf16_lossy(tag));
                    let variant = union_variant_index(union, &value, span)?;
                    let base = if let ExprKind::UnionTag(base) = left.kind {
                        base
                    } else if let ExprKind::UnionTag(base) = right.kind {
                        base
                    } else {
                        unreachable!()
                    };
                    return Ok(Expr {
                        kind: ExprKind::UnionTagTest {
                            base,
                            variant,
                            negated: op == BinaryOp::NotEqual,
                        },
                        ty: Type::Bool,
                        span,
                    });
                }
                let unified = unify_equality_types(&left, &right).ok_or_else(|| {
                    Diagnostic::new(
                        span,
                        format!(
                            "cannot compare `{}` and `{}`",
                            left.ty.display_name(),
                            right.ty.display_name()
                        ),
                    )
                })?;
                left = self.coerce(left, &unified, span)?;
                right = self.coerce(right, &unified, span)?;
                Type::Bool
            }
            BinaryOp::Less | BinaryOp::LessEqual | BinaryOp::Greater | BinaryOp::GreaterEqual => {
                let unified = unify_numeric_types(&left, &right).ok_or_else(|| {
                    Diagnostic::new(
                        span,
                        format!(
                            "comparison requires compatible numeric operands, found `{}` and `{}`",
                            left.ty.display_name(),
                            right.ty.display_name()
                        ),
                    )
                })?;
                left = self.coerce(left, &unified, span)?;
                right = self.coerce(right, &unified, span)?;
                Type::Bool
            }
            BinaryOp::BitAnd | BinaryOp::BitXor | BinaryOp::BitOr => {
                let unified = unify_integer_types(&left, &right).ok_or_else(|| {
                    Diagnostic::new(
                        span,
                        format!(
                            "bitwise operator requires compatible integer operands, found `{}` and `{}`",
                            left.ty.display_name(),
                            right.ty.display_name()
                        ),
                    )
                })?;
                left = self.coerce(left, &unified, span)?;
                right = self.coerce(right, &unified, span)?;
                unified
            }
            BinaryOp::ShiftLeft | BinaryOp::ShiftRight => {
                let unified = unify_integer_types(&left, &right).ok_or_else(|| {
                    Diagnostic::new(
                        span,
                        format!(
                            "shift requires compatible integer operands, found `{}` and `{}`",
                            left.ty.display_name(),
                            right.ty.display_name()
                        ),
                    )
                })?;
                left = self.coerce(left, &unified, span)?;
                right = self.coerce(right, &unified, span)?;
                unified
            }
            BinaryOp::Add
            | BinaryOp::Subtract
            | BinaryOp::Multiply
            | BinaryOp::Divide
            | BinaryOp::Remainder => {
                let unified = unify_numeric_types(&left, &right).ok_or_else(|| {
                    Diagnostic::new(
                        span,
                        format!(
                            "operator requires compatible numeric operands, found `{}` and `{}`",
                            left.ty.display_name(),
                            right.ty.display_name()
                        ),
                    )
                })?;
                left = self.coerce(left, &unified, span)?;
                right = self.coerce(right, &unified, span)?;
                unified
            }
        };
        Ok(Expr {
            kind: ExprKind::Binary {
                op,
                left: Box::new(left),
                right: Box::new(right),
            },
            ty: result_type,
            span,
        })
    }

    fn check_call(
        &mut self,
        callee: &AstExpr,
        args: &[AstExpr],
        span: Span,
    ) -> Result<Expr, Diagnostic> {
        let symbols = &self.module_symbols[self.current_module()];
        let (name, candidates) = match &callee.kind {
            AstExprKind::Ident(name) => {
                if self.lookup(name).is_some() || symbols.namespaces.contains_key(name) {
                    return Err(Diagnostic::new(
                        callee.span,
                        format!("`{name}` is not callable"),
                    ));
                }
                if let Some(candidates) = symbols
                    .local_functions
                    .get(name)
                    .or_else(|| symbols.imports.get(name))
                {
                    (Cow::Borrowed(name.as_str()), candidates)
                } else if let Some(expression) =
                    self.check_intrinsic(name, callee.span, args, span)?
                {
                    return Ok(expression);
                } else {
                    let message = if self.type_is_in_scope(name) {
                        format!(
                            "`{name}` is a type, not a function; construct a value with a factory function or a record literal"
                        )
                    } else {
                        format!("unknown function `{name}`")
                    };
                    return Err(Diagnostic::new(callee.span, message));
                }
            }
            AstExprKind::Member {
                base,
                name,
                name_span,
            } => {
                let namespace = match &base.kind {
                    AstExprKind::Ident(root) if self.lookup(root).is_none() => {
                        Some(Cow::Borrowed(root.as_str()))
                    }
                    AstExprKind::Member {
                        base: owner,
                        name: child,
                        ..
                    } => match &owner.kind {
                        AstExprKind::Ident(root) if self.lookup(root).is_none() => {
                            Some(Cow::Owned(format!("{root}.{child}")))
                        }
                        _ => None,
                    },
                    _ => None,
                };
                if let Some(namespace) = namespace
                    && let Some(target) = symbols.namespaces.get(namespace.as_ref())
                {
                    let candidates = match self.module_symbols[*target].exports.get(name) {
                        Some(candidates) => candidates,
                        None => {
                            let is_type = self
                                .type_declarations
                                .get(&(*target, name.clone()))
                                .is_some_and(|declaration| declaration.exported);
                            let message = if is_type {
                                format!(
                                    "`{namespace}.{name}` is a type, not a function; construct a value with a factory function or a record literal"
                                )
                            } else {
                                format!(
                                    "namespace `{namespace}` does not export a function named `{name}`"
                                )
                            };
                            return Err(Diagnostic::new(*name_span, message));
                        }
                    };
                    (Cow::Owned(format!("{namespace}.{name}")), candidates)
                } else {
                    let value = self.check_expr(base, None)?;
                    if name != "toString" {
                        return Err(Diagnostic::new(
                            *name_span,
                            format!("unsupported method `.{name}()` in the native subset"),
                        ));
                    }
                    if !args.is_empty() {
                        return Err(Diagnostic::new(
                            span,
                            "only zero-argument `toString()` is supported",
                        ));
                    }
                    return self.check_to_string(value, span);
                }
            }
            _ => {
                return Err(Diagnostic::new(
                    callee.span,
                    "expected a named function or supported method",
                ));
            }
        };
        let selection = if let [target] = candidates.as_slice() {
            (*target, None)
        } else {
            self.resolve_overload(&name, candidates.clone(), args, span)?
        };
        let target = selection.0;
        let (typed_args, return_type) =
            self.check_invocation(&name, callee.span, selection, args, span)?;
        Ok(Expr {
            kind: ExprKind::Call {
                callee: target,
                args: typed_args,
            },
            ty: return_type,
            span,
        })
    }

    fn check_invocation(
        &mut self,
        name: &str,
        callee_span: Span,
        (target, resolved_args): (Callee, Option<Vec<Expr>>),
        args: &[AstExpr],
        span: Span,
    ) -> Result<(Vec<Expr>, Type), Diagnostic> {
        let (params, return_type) = self.call_signature(target);
        let params = params.to_vec();
        let return_type = return_type.clone();
        let needs_unsafe = matches!(target, Callee::Extern(_))
            || params.iter().any(contains_ptr)
            || contains_ptr(&return_type);
        if needs_unsafe {
            self.require_unsafe(
                callee_span,
                format!("calling native or pointer-taking function `{name}`"),
            )?;
        }

        let typed_args = match resolved_args {
            Some(args) => args,
            None => self.check_call_arguments(name, args, &params, span)?,
        };
        self.collect_slice_type(&return_type);
        Ok((typed_args, return_type))
    }

    fn check_call_arguments(
        &mut self,
        callee: &str,
        args: &[AstExpr],
        params: &[Type],
        span: Span,
    ) -> Result<Vec<Expr>, Diagnostic> {
        if args.len() != params.len() {
            return Err(Diagnostic::new(
                span,
                format!(
                    "function `{callee}` expects {} arguments but received {}",
                    params.len(),
                    args.len()
                ),
            ));
        }
        let mut typed_args = Vec::with_capacity(args.len());
        for (index, (argument, parameter)) in args.iter().zip(params).enumerate() {
            let typed = self
                .check_expr(argument, Some(parameter))
                .map_err(|mut error| {
                    error.message = format!(
                        "argument {} of `{callee}` expects `{}`: {}",
                        index + 1,
                        parameter.display_name(),
                        error.message
                    );
                    error
                })?;
            typed_args.push(typed);
        }
        Ok(typed_args)
    }

    fn resolve_overload(
        &mut self,
        name: &str,
        candidates: Vec<Callee>,
        args: &[AstExpr],
        span: Span,
    ) -> Result<(Callee, Option<Vec<Expr>>), Diagnostic> {
        let with_arity: Vec<_> = candidates
            .iter()
            .copied()
            .filter(|target| self.call_signature(*target).0.len() == args.len())
            .collect();
        match with_arity.as_slice() {
            [] => {
                return Err(Diagnostic::new(
                    span,
                    format!(
                        "no overload of `{name}` accepts {} arguments; candidates: {}",
                        args.len(),
                        self.describe_overloads(name, candidates.iter().copied())
                    ),
                ));
            }
            [target] => return Ok((*target, None)),
            _ => {}
        }

        // Infer ordinary expressions once. Only literals that need a parameter
        // type are checked in context, once per distinct type at that position.
        let mut arguments = args
            .iter()
            .map(|expression| {
                if matches!(
                    expression.kind,
                    AstExprKind::Record(_) | AstExprKind::Array(_)
                ) {
                    Ok(OverloadArgument::Contextual {
                        expression,
                        checked: HashMap::new(),
                    })
                } else {
                    self.check_expr(expression, None)
                        .map(OverloadArgument::Inferred)
                }
            })
            .collect::<Result<Vec<_>, _>>()?;

        let mut viable = Vec::new();
        for target in with_arity.iter().copied() {
            let params = self.call_signature(target).0.to_vec();
            let ranks = arguments
                .iter_mut()
                .zip(&params)
                .map(|(argument, param)| match argument {
                    OverloadArgument::Inferred(value) if &value.ty == param => Some(false),
                    OverloadArgument::Inferred(value) => {
                        implicit_conversion(value, param).ok().map(|_| true)
                    }
                    OverloadArgument::Contextual {
                        expression,
                        checked,
                    } => checked
                        .entry(param.abi_key())
                        .or_insert_with(|| self.check_expr(expression, Some(param)).ok())
                        .as_ref()
                        .map(|_| false),
                })
                .collect::<Option<Vec<_>>>();
            if let Some(ranks) = ranks {
                viable.push((target, ranks));
            }
        }
        if viable.is_empty() {
            return Err(Diagnostic::new(
                span,
                format!(
                    "no overload of `{name}` matches the argument types; candidates: {}",
                    self.describe_overloads(name, with_arity.into_iter())
                ),
            ));
        }
        // A better candidate has fewer conversions. Check that the candidate
        // with the fewest also wins the positional comparison against every other match.
        let (best, (target, ranks)) = viable
            .iter()
            .enumerate()
            .min_by_key(|(_, (_, ranks))| ranks.iter().filter(|&&converted| converted).count())
            .expect("at least one viable overload");
        if viable
            .iter()
            .enumerate()
            .any(|(index, (_, other))| index != best && !better_overload(ranks, other))
        {
            return Err(Diagnostic::new(
                span,
                format!(
                    "ambiguous call to `{name}`; matching overloads: {}; add an explicit argument type",
                    self.describe_overloads(name, viable.iter().map(|(target, _)| *target))
                ),
            ));
        }
        let params = self.call_signature(*target).0.to_vec();
        let resolved = arguments
            .into_iter()
            .zip(&params)
            .map(|(argument, param)| match argument {
                OverloadArgument::Inferred(value) => {
                    let span = value.span;
                    self.coerce(value, param, span)
                }
                OverloadArgument::Contextual { mut checked, .. } => Ok(checked
                    .remove(&param.abi_key())
                    .flatten()
                    .expect("matched argument")),
            })
            .collect::<Result<Vec<_>, _>>()?;
        Ok((*target, Some(resolved)))
    }

    fn describe_overloads(&self, name: &str, candidates: impl Iterator<Item = Callee>) -> String {
        candidates
            .map(|target| display_signature(name, self.call_signature(target).0))
            .collect::<Vec<_>>()
            .join(", ")
    }

    fn check_intrinsic(
        &mut self,
        callee: &str,
        callee_span: Span,
        args: &[AstExpr],
        span: Span,
    ) -> Result<Option<Expr>, Diagnostic> {
        let intrinsic = match callee {
            "writeStdout" if self.unit.std_module == Some(self.current_module) => {
                Intrinsic::WriteStdout
            }
            "addressOf" => Intrinsic::AddressOf,
            "ptrRead" => Intrinsic::PtrRead,
            "ptrWrite" => Intrinsic::PtrWrite,
            "ptrReadVolatile" => Intrinsic::PtrReadVolatile,
            "ptrWriteVolatile" => Intrinsic::PtrWriteVolatile,
            "ptrOffset" => Intrinsic::PtrOffset,
            "ptrIsNull" => Intrinsic::PtrIsNull,
            "asm" => Intrinsic::InlineAsm,
            "argumentCount" => Intrinsic::ArgumentCount,
            "argument" => Intrinsic::Argument,
            "nullPtr" => Intrinsic::NullPtr,
            "sizeOf" => Intrinsic::SizeOf,
            _ => return Ok(None),
        };

        if !matches!(
            intrinsic,
            Intrinsic::WriteStdout
                | Intrinsic::PtrIsNull
                | Intrinsic::ArgumentCount
                | Intrinsic::SizeOf
        ) {
            self.require_unsafe(callee_span, format!("calling `{callee}`"))?;
        }

        let expression = match intrinsic {
            Intrinsic::WriteStdout => {
                expect_intrinsic_arity(callee, args, 2, span)?;
                let value = self.check_expr(&args[0], None)?;
                check_string_convertible(&value)?;
                let newline = self.check_bool(&args[1])?;
                Expr {
                    kind: ExprKind::Call {
                        callee: Callee::Intrinsic(intrinsic),
                        args: vec![value, newline],
                    },
                    ty: Type::Void,
                    span,
                }
            }
            Intrinsic::SizeOf => {
                expect_intrinsic_arity(callee, args, 1, span)?;
                let value = self.check_expr(&args[0], None)?;
                if matches!(value.ty, Type::Void | Type::Array(_, _)) {
                    return Err(Diagnostic::new(
                        span,
                        "sizeOf requires a scalar, pointer or record value",
                    ));
                }
                Expr {
                    kind: ExprKind::Call {
                        callee: Callee::Intrinsic(intrinsic),
                        args: vec![value],
                    },
                    ty: Type::Usize,
                    span,
                }
            }
            Intrinsic::NullPtr => {
                expect_intrinsic_arity(callee, args, 0, span)?;
                Expr {
                    kind: ExprKind::Call {
                        callee: Callee::Intrinsic(intrinsic),
                        args: Vec::new(),
                    },
                    ty: Type::Ptr(Box::new(Type::U8)),
                    span,
                }
            }
            Intrinsic::ArgumentCount => {
                expect_intrinsic_arity(callee, args, 0, span)?;
                Expr {
                    kind: ExprKind::Call {
                        callee: Callee::Intrinsic(intrinsic),
                        args: Vec::new(),
                    },
                    ty: Type::Usize,
                    span,
                }
            }
            Intrinsic::Argument => {
                expect_intrinsic_arity(callee, args, 1, span)?;
                let index = self.check_expr(&args[0], Some(&Type::Usize))?;
                Expr {
                    kind: ExprKind::Call {
                        callee: Callee::Intrinsic(intrinsic),
                        args: vec![index],
                    },
                    ty: Type::Ptr(Box::new(Type::U8)),
                    span,
                }
            }
            Intrinsic::AddressOf => {
                expect_intrinsic_arity(callee, args, 1, span)?;
                let target = self.check_lvalue(&args[0])?;
                let value_type = lvalue_type(&target);
                if !(value_type.is_primitive()
                    || matches!(value_type, Type::Record(_) | Type::Union(_) | Type::Ptr(_)))
                {
                    return Err(Diagnostic::new(
                        args[0].span,
                        format!(
                            "`addressOf` cannot form a pointer to `{}`",
                            value_type.display_name()
                        ),
                    ));
                }
                Expr {
                    ty: Type::Ptr(Box::new(value_type.clone())),
                    kind: ExprKind::AddressOf(Box::new(target)),
                    span,
                }
            }
            Intrinsic::PtrRead | Intrinsic::PtrReadVolatile => {
                expect_intrinsic_arity(callee, args, 1, span)?;
                let pointer = self.check_expr(&args[0], None)?;
                let pointee = pointer_pointee(&pointer.ty).cloned().ok_or_else(|| {
                    Diagnostic::new(
                        args[0].span,
                        format!(
                            "`{callee}` expects `Ptr<T>`, found `{}`",
                            pointer.ty.display_name()
                        ),
                    )
                })?;
                Expr {
                    kind: ExprKind::Call {
                        callee: Callee::Intrinsic(intrinsic),
                        args: vec![pointer],
                    },
                    ty: pointee,
                    span,
                }
            }
            Intrinsic::PtrWrite | Intrinsic::PtrWriteVolatile => {
                expect_intrinsic_arity(callee, args, 2, span)?;
                let pointer = self.check_expr(&args[0], None)?;
                let pointee = pointer_pointee(&pointer.ty).cloned().ok_or_else(|| {
                    Diagnostic::new(
                        args[0].span,
                        format!(
                            "`{callee}` expects `Ptr<T>`, found `{}`",
                            pointer.ty.display_name()
                        ),
                    )
                })?;
                let value = self.check_expr(&args[1], Some(&pointee))?;
                Expr {
                    kind: ExprKind::Call {
                        callee: Callee::Intrinsic(intrinsic),
                        args: vec![pointer, value],
                    },
                    ty: Type::Void,
                    span,
                }
            }
            Intrinsic::PtrOffset => {
                expect_intrinsic_arity(callee, args, 2, span)?;
                let pointer = self.check_expr(&args[0], None)?;
                let pointee = pointer_pointee(&pointer.ty).cloned().ok_or_else(|| {
                    Diagnostic::new(
                        args[0].span,
                        format!(
                            "`ptrOffset` expects `Ptr<T>`, found `{}`",
                            pointer.ty.display_name()
                        ),
                    )
                })?;
                let offset = self.check_expr(&args[1], Some(&Type::Usize))?;
                Expr {
                    kind: ExprKind::Call {
                        callee: Callee::Intrinsic(intrinsic),
                        args: vec![pointer, offset],
                    },
                    ty: Type::Ptr(Box::new(pointee)),
                    span,
                }
            }
            Intrinsic::PtrIsNull => {
                expect_intrinsic_arity(callee, args, 1, span)?;
                let pointer = self.check_expr(&args[0], None)?;
                if pointer_pointee(&pointer.ty).is_none() {
                    return Err(Diagnostic::new(
                        args[0].span,
                        format!(
                            "`ptrIsNull` expects `Ptr<T>`, found `{}`",
                            pointer.ty.display_name()
                        ),
                    ));
                }
                Expr {
                    kind: ExprKind::Call {
                        callee: Callee::Intrinsic(intrinsic),
                        args: vec![pointer],
                    },
                    ty: Type::Bool,
                    span,
                }
            }
            Intrinsic::InlineAsm => {
                expect_intrinsic_arity(callee, args, 1, span)?;
                let template = self.check_expr(&args[0], Some(&Type::String))?;
                let ExprKind::String(units) = &template.kind else {
                    return Err(Diagnostic::new(
                        args[0].span,
                        "`asm` requires a string literal template",
                    ));
                };
                let text = String::from_utf16(units).map_err(|_| {
                    Diagnostic::new(args[0].span, "assembly template is not valid UTF-16")
                })?;
                if !text.is_ascii() || text.contains('\0') {
                    return Err(Diagnostic::new(
                        args[0].span,
                        "the first inline assembly form requires an ASCII template without NUL",
                    ));
                }
                if !matches!(text.trim(), "" | "nop" | "nop;") {
                    return Err(Diagnostic::new(
                        args[0].span,
                        "the current inline assembly form only accepts the no-op template `nop`; \
                         register, memory and control-flow clobbers need the operand-bearing form",
                    ));
                }
                Expr {
                    kind: ExprKind::Call {
                        callee: Callee::Intrinsic(intrinsic),
                        args: vec![template],
                    },
                    ty: Type::Void,
                    span,
                }
            }
        };
        Ok(Some(expression))
    }

    fn require_unsafe(
        &self,
        span: Span,
        operation: impl std::fmt::Display,
    ) -> Result<(), Diagnostic> {
        if self.unsafe_depth > 0 {
            Ok(())
        } else {
            Err(Diagnostic::new(
                span,
                format!("{operation} requires an `unsafe(() => {{ ... }})` block"),
            ))
        }
    }

    fn check_index_expr(&mut self, index: &AstExpr) -> Result<Expr, Diagnostic> {
        let typed = self.check_expr(index, None)?;
        if typed.ty == Type::Usize {
            return Ok(typed);
        }
        if is_number_literal(&typed) {
            return self.coerce(typed, &Type::Usize, index.span);
        }
        Err(Diagnostic::new(
            index.span,
            format!(
                "index must have type `usize` or be an integer literal, found `{}`",
                typed.ty.display_name()
            ),
        ))
    }

    fn check_lvalue(&mut self, expression: &AstExpr) -> Result<LValue, Diagnostic> {
        self.check_lvalue_access(expression, true)
    }

    fn check_lvalue_access(
        &mut self,
        expression: &AstExpr,
        direct: bool,
    ) -> Result<LValue, Diagnostic> {
        match &expression.kind {
            AstExprKind::Member {
                base,
                name,
                name_span,
            } => {
                let base = self.check_lvalue_access(base, false)?;
                let Type::Record(record) = lvalue_type(&base) else {
                    if let Type::Union(union) = lvalue_type(&base) {
                        let mut declared_readonly = union.variants.iter().filter_map(|variant| {
                            let readonly = variant.readonly_fields.contains(name);
                            let present = readonly
                                || union.discriminant == *name
                                || variant.fields.iter().any(|(field, _)| field == name);
                            present.then_some(readonly)
                        });
                        if direct
                            && declared_readonly.next() == Some(true)
                            && declared_readonly.all(|readonly| readonly)
                        {
                            return Err(readonly_field_assignment(*name_span));
                        }
                        return Err(Diagnostic::new(
                            *name_span,
                            "union fields are immutable; replace the entire union value",
                        ));
                    }
                    return Err(Diagnostic::new(
                        *name_span,
                        "field assignment requires a record",
                    ));
                };
                if direct && record.readonly_fields.contains(name) {
                    return Err(readonly_field_assignment(*name_span));
                }
                let ty = record
                    .fields
                    .iter()
                    .find(|(field, _)| field == name)
                    .map(|(_, ty)| ty.clone())
                    .ok_or_else(|| {
                        Diagnostic::new(*name_span, format!("unknown field `{name}`"))
                    })?;
                Ok(LValue::Field {
                    base: Box::new(base),
                    name: name.clone(),
                    ty,
                })
            }
            AstExprKind::Ident(name) => {
                let Some(binding) = self.lookup(name).cloned() else {
                    return Err(Diagnostic::new(
                        expression.span,
                        format!("unknown value `{name}`"),
                    ));
                };
                if !binding.mutable {
                    return Err(Diagnostic::new(
                        expression.span,
                        format!("cannot assign to immutable `{name}`"),
                    ));
                }
                Ok(LValue::Local {
                    local: binding.id,
                    ty: binding.ty,
                })
            }
            AstExprKind::Index { base, index } => {
                let base_expr = self.check_expr(base, None)?;
                let ExprKind::Local(base_local) = base_expr.kind else {
                    return Err(Diagnostic::new(
                        base.span,
                        "the native subset indexes local arrays and slices only",
                    ));
                };
                let Some(element_type) = base_expr.ty.slice_element().cloned() else {
                    return Err(Diagnostic::new(
                        base.span,
                        format!("type `{}` cannot be indexed", base_expr.ty.display_name()),
                    ));
                };
                match &base_expr.ty {
                    Type::Slice(_) => {
                        return Err(Diagnostic::new(
                            base.span,
                            "cannot write through a read-only `Slice<T>`",
                        ));
                    }
                    Type::Array(_, _) => {
                        let binding = self
                            .lookup_local(base_local)
                            .ok_or_else(|| Diagnostic::new(base.span, "unknown array binding"))?;
                        if !binding.mutable {
                            return Err(Diagnostic::new(
                                base.span,
                                "cannot mutate a `const` array",
                            ));
                        }
                    }
                    Type::MutSlice(_) if element_type == Type::String => {
                        self.require_unsafe(
                            base.span,
                            "writing a string into borrowed mutable storage".to_owned(),
                        )?;
                    }
                    Type::MutSlice(_) => {}
                    _ => unreachable!("slice_element only returns indexable types"),
                }
                let index = self.check_index_expr(index)?;
                check_static_array_index(&base_expr.ty, &index, expression.span)?;
                Ok(LValue::Index {
                    base: base_local,
                    base_type: base_expr.ty,
                    index,
                    element_type,
                })
            }
            _ => Err(Diagnostic::new(
                expression.span,
                "assignment target must be a variable or indexed value",
            )),
        }
    }

    fn coerce(&mut self, expression: Expr, target: &Type, span: Span) -> Result<Expr, Diagnostic> {
        if &expression.ty == target {
            return Ok(expression);
        }
        let kind = match implicit_conversion(&expression, target) {
            Ok(ImplicitConversion::IntegerLiteral(value)) => ExprKind::IntLiteral(value),
            Ok(ImplicitConversion::SliceView { local, length }) => {
                let Type::Slice(element) = target else {
                    unreachable!()
                };
                ExprKind::SliceFromArray {
                    local,
                    element_type: (**element).clone(),
                    length,
                }
            }
            Err(ConversionError::ArrayNeedsLocal) => {
                return Err(Diagnostic::new(
                    span,
                    "array literals must be bound to a local before they are viewed as slices",
                ));
            }
            Err(ConversionError::Mismatch) => {
                return Err(Diagnostic::new(
                    span,
                    format!(
                        "expected `{}`, found `{}`",
                        target.display_name(),
                        expression.ty.display_name()
                    ),
                ));
            }
        };
        Ok(Expr {
            kind,
            ty: target.clone(),
            span,
        })
    }

    fn type_is_in_scope(&self, name: &str) -> bool {
        if self
            .type_declarations
            .contains_key(&(self.current_module, name.to_owned()))
        {
            return true;
        }
        for item in &self.unit.modules[self.current_module].items {
            let Item::Import(import) = item else {
                continue;
            };
            let ImportBindings::Named(names) = &import.bindings else {
                continue;
            };
            if !names.iter().any(|imported| imported.name == name) {
                continue;
            }
            let target = import.target.expect("loader resolved the import");
            if self
                .type_declarations
                .get(&(target, name.to_owned()))
                .is_some_and(|record| record.exported)
            {
                return true;
            }
        }
        false
    }

    fn resolve_type(&mut self, reference: &TypeRef) -> Result<Type, Diagnostic> {
        match reference.name.as_str() {
            "void" if reference.args.is_empty() => Ok(Type::Void),
            "boolean" if reference.args.is_empty() => Ok(Type::Bool),
            "number" if reference.args.is_empty() => Ok(Type::Number),
            "u8" if reference.args.is_empty() => Ok(Type::U8),
            "u32" if reference.args.is_empty() => Ok(Type::U32),
            "i32" if reference.args.is_empty() => Ok(Type::I32),
            "usize" if reference.args.is_empty() => Ok(Type::Usize),
            "string" if reference.args.is_empty() => Ok(Type::String),
            "Ptr" => {
                let inner = self.single_type_argument(reference)?;
                if !(inner.is_primitive()
                    || matches!(inner, Type::Record(_) | Type::Union(_) | Type::Ptr(_)))
                {
                    return Err(Diagnostic::new(
                        reference.span,
                        "`Ptr<T>` currently supports scalar, pointer, record and discriminated union element types",
                    ));
                }
                Ok(Type::Ptr(Box::new(inner)))
            }
            "Slice" | "MutSlice" => {
                let inner = self.single_type_argument(reference)?;
                if !inner.is_primitive() || inner == Type::Void {
                    return Err(Diagnostic::new(
                        reference.span,
                        format!(
                            "`{}` currently supports primitive element types",
                            reference.name
                        ),
                    ));
                }
                let result = if reference.name == "Slice" {
                    Type::Slice(Box::new(inner))
                } else {
                    Type::MutSlice(Box::new(inner))
                };
                self.used_slice_types.insert(result.clone());
                Ok(result)
            }
            "Array" => {
                if reference.args.len() != 2 {
                    return Err(Diagnostic::new(
                        reference.span,
                        "`Array<T, N>` requires an element type and a constant length",
                    ));
                }
                let TypeArg::Type(element) = &reference.args[0] else {
                    return Err(Diagnostic::new(
                        reference.span,
                        "the first `Array` type argument must be a type",
                    ));
                };
                let TypeArg::Const(length) = reference.args[1] else {
                    return Err(Diagnostic::new(
                        reference.span,
                        "the second `Array` type argument must be a constant length",
                    ));
                };
                if length == 0 {
                    return Err(Diagnostic::new(
                        reference.span,
                        "zero-length fixed arrays are not supported",
                    ));
                }
                let element = self.resolve_type(element)?;
                if !element.is_primitive() {
                    return Err(Diagnostic::new(
                        reference.span,
                        "fixed arrays currently require primitive element types",
                    ));
                }
                Ok(Type::Array(
                    Box::new(element),
                    usize::try_from(length).map_err(|_| {
                        Diagnostic::new(reference.span, "array length does not fit on this target")
                    })?,
                ))
            }
            "void" => Err(Diagnostic::new(
                reference.span,
                "`void` does not take type arguments",
            )),
            other if reference.args.is_empty() => {
                if self
                    .type_declarations
                    .contains_key(&(self.current_module, other.to_owned()))
                {
                    return self.resolve_aggregate(self.current_module, other, reference.span);
                }
                let imports = self.unit.modules[self.current_module]
                    .items
                    .iter()
                    .filter_map(|item| match item {
                        Item::Import(import) => Some(import),
                        _ => None,
                    });
                for import in imports {
                    if let ImportBindings::Named(names) = &import.bindings
                        && names.iter().any(|name| name.name == other)
                    {
                        let target = import.target.expect("loader resolved the import");
                        if self
                            .type_declarations
                            .get(&(target, other.to_owned()))
                            .is_some_and(|record| record.exported)
                        {
                            return self.resolve_aggregate(target, other, reference.span);
                        }
                    }
                }
                Err(Diagnostic::new(
                    reference.span,
                    format!("unknown type `{other}`"),
                ))
            }
            other => Err(Diagnostic::new(
                reference.span,
                format!("unknown generic type `{other}`"),
            )),
        }
    }

    fn single_type_argument(&mut self, reference: &TypeRef) -> Result<Type, Diagnostic> {
        if reference.args.len() != 1 {
            return Err(Diagnostic::new(
                reference.span,
                format!("`{}` requires one type argument", reference.name),
            ));
        }
        let TypeArg::Type(argument) = &reference.args[0] else {
            return Err(Diagnostic::new(
                reference.span,
                format!("`{}` requires a type argument", reference.name),
            ));
        };
        self.resolve_type(argument)
    }

    fn check_extern_signature(
        &mut self,
        declaration: &FunctionDecl,
        params: &[Type],
        return_type: &Type,
    ) -> bool {
        let valid =
            params.iter().all(extern_parameter_abi_type) && extern_return_abi_type(return_type);
        if !valid {
            self.diagnostics.push(Diagnostic::new(
                declaration.span,
                format!(
                    "external function `{}` uses a type that is not supported at the C ABI boundary",
                    declaration.name
                ),
            ));
        }
        valid
    }

    fn find_extern(&self, link_name: &str) -> Option<ExternId> {
        self.externs
            .iter()
            .position(|external| external.link_name == link_name)
    }

    fn collect_slice_type(&mut self, ty: &Type) {
        if matches!(ty, Type::Slice(_) | Type::MutSlice(_)) {
            self.used_slice_types.insert(ty.clone());
        }
    }

    fn push_scope(&mut self) {
        self.local_scopes.push(HashMap::new());
    }

    fn pop_scope(&mut self) {
        self.local_scopes.pop();
    }

    fn bind(&mut self, name: String, id: LocalId, ty: Type, mutable: bool) -> bool {
        let scope = self.local_scopes.last_mut().expect("scope exists");
        if scope.contains_key(&name) {
            return false;
        }
        scope.insert(name, LocalBinding { id, ty, mutable });
        true
    }

    fn lookup(&self, name: &str) -> Option<&LocalBinding> {
        self.local_scopes
            .iter()
            .rev()
            .find_map(|scope| scope.get(name))
    }

    fn lookup_local(&self, id: LocalId) -> Option<&LocalBinding> {
        self.local_scopes
            .iter()
            .rev()
            .flat_map(|scope| scope.values())
            .find(|binding| binding.id == id)
    }

    fn current_module(&self) -> usize {
        self.current_module
    }
}

fn module_slug(
    module_id: usize,
    source_path: &std::path::Path,
    root_parent: Option<&std::path::Path>,
) -> String {
    let relative = root_parent
        .and_then(|root| source_path.strip_prefix(root).ok())
        .unwrap_or(source_path);
    let displayed = relative.to_string_lossy();
    let mut hash = 0xcbf29ce484222325u64;
    for byte in displayed.as_bytes() {
        hash ^= u64::from(*byte);
        hash = hash.wrapping_mul(0x100000001b3);
    }
    let without_extension = relative.with_extension("");
    let mut slug = without_extension
        .components()
        .map(|component| component.as_os_str().to_string_lossy())
        .collect::<Vec<_>>()
        .join("_");
    slug = slug
        .chars()
        .map(|character| {
            if character.is_ascii_alphanumeric() || character == '_' {
                character
            } else {
                '_'
            }
        })
        .collect();
    if slug.is_empty() {
        format!("module_{module_id}_{hash:016x}")
    } else {
        format!("{slug}_{hash:016x}")
    }
}

fn sanitize_identifier(name: &str) -> String {
    name.chars()
        .map(|character| {
            if character.is_ascii_alphanumeric() || character == '_' {
                character
            } else {
                '_'
            }
        })
        .collect()
}

fn display_signature(name: &str, params: &[Type]) -> String {
    let params = params
        .iter()
        .map(Type::display_name)
        .collect::<Vec<_>>()
        .join(", ");
    format!("{name}({params})")
}

fn better_overload(candidate: &[bool], other: &[bool]) -> bool {
    candidate != other
        && candidate
            .iter()
            .zip(other)
            .all(|(converted, other_converted)| !converted || *other_converted)
}

fn field_layout(fields: &[(String, Type)]) -> String {
    fields
        .iter()
        .map(|(name, ty)| format!("{name}:{};", ty.abi_key()))
        .collect()
}

fn aggregate_c_name(kind: &str, slug: &str, name: &str, layout: &str) -> String {
    format!(
        "xts_{kind}_{slug}_{}_{:016x}_{:016x}",
        sanitize_identifier(name),
        stable_hash(name.as_bytes()),
        stable_hash(layout.as_bytes())
    )
}

fn readonly_fields(fields: &[TypeField]) -> BTreeSet<String> {
    fields
        .iter()
        .filter(|field| field.readonly)
        .map(|field| field.name.clone())
        .collect()
}

fn readonly_field_assignment(span: Span) -> Diagnostic {
    Diagnostic::new(
        span,
        "readonly field cannot be modified after initialization",
    )
    .with_code("readonly_field_assignment")
}

fn tag_type(tag: &TagValue) -> Type {
    match tag {
        TagValue::String(_) => Type::String,
        TagValue::Bool(_) => Type::Bool,
    }
}

fn union_variant_index(
    union: &UnionType,
    value: &TagValue,
    span: Span,
) -> Result<usize, Diagnostic> {
    union
        .variants
        .iter()
        .position(|variant| &variant.tag == value)
        .ok_or_else(|| {
            Diagnostic::new(
                span,
                format!("unknown union tag `{value}` in `{}`", union.name),
            )
            .with_code("unknown_union_tag")
        })
}

fn implicit_conversion(
    expression: &Expr,
    target: &Type,
) -> Result<ImplicitConversion, ConversionError> {
    if let ExprKind::Number(value) = expression.kind
        && let Some(integer) = integer_literal(value, target)
    {
        return Ok(ImplicitConversion::IntegerLiteral(integer));
    }
    if let (Type::Array(element, length), Type::Slice(target_element)) = (&expression.ty, target)
        && element == target_element
    {
        return match expression.kind {
            ExprKind::Local(local) => Ok(ImplicitConversion::SliceView {
                local,
                length: *length,
            }),
            _ => Err(ConversionError::ArrayNeedsLocal),
        };
    }
    Err(ConversionError::Mismatch)
}

fn stable_hash(bytes: &[u8]) -> u64 {
    let mut hash = 0xcbf29ce484222325u64;
    for byte in bytes {
        hash ^= u64::from(*byte);
        hash = hash.wrapping_mul(0x100000001b3);
    }
    hash
}

fn statement_exits_block(statement: &Stmt) -> bool {
    match &statement.kind {
        StmtKind::Return(_) | StmtKind::Break | StmtKind::Continue => true,
        StmtKind::If {
            then_branch,
            else_branch: Some(else_branch),
            ..
        } => statement_exits_block(then_branch) && statement_exits_block(else_branch),
        StmtKind::Switch { always_exits, .. } => *always_exits,
        StmtKind::Block(block) | StmtKind::Unsafe(block) => {
            block.statements.last().is_some_and(statement_exits_block)
        }
        _ => false,
    }
}

fn collect_inferred_locals(block: &Block, locals: &mut Vec<InferredLocal>) {
    for statement in &block.statements {
        collect_statement_inferred_locals(statement, locals);
    }
}

fn collect_statement_inferred_locals(statement: &Stmt, locals: &mut Vec<InferredLocal>) {
    match &statement.kind {
        StmtKind::Let {
            name,
            name_span,
            ty,
            inferred: true,
            ..
        } => locals.push(InferredLocal {
            name: name.clone(),
            name_span: *name_span,
            ty: ty.clone(),
        }),
        StmtKind::If {
            then_branch,
            else_branch,
            ..
        } => {
            collect_statement_inferred_locals(then_branch, locals);
            if let Some(else_branch) = else_branch {
                collect_statement_inferred_locals(else_branch, locals);
            }
        }
        StmtKind::Switch { arms, .. } => {
            for arm in arms {
                collect_inferred_locals(&arm.body, locals);
            }
        }
        StmtKind::While { body, .. } => collect_inferred_locals(body, locals),
        StmtKind::For {
            init, update, body, ..
        } => {
            if let Some(init) = init {
                collect_statement_inferred_locals(init, locals);
            }
            if let Some(update) = update {
                collect_statement_inferred_locals(update, locals);
            }
            collect_inferred_locals(body, locals);
        }
        StmtKind::Block(block) | StmtKind::Unsafe(block) => {
            collect_inferred_locals(block, locals);
        }
        StmtKind::Let {
            inferred: false, ..
        }
        | StmtKind::Return(_)
        | StmtKind::Break
        | StmtKind::Continue
        | StmtKind::Expr(_)
        | StmtKind::Assign { .. }
        | StmtKind::IncDec { .. } => {}
    }
}

fn lvalue_type(value: &LValue) -> &Type {
    match value {
        LValue::Field { ty, .. } => ty,
        LValue::Local { ty, .. } => ty,
        LValue::Index { element_type, .. } => element_type,
    }
}

fn integer_literal(value: f64, target: &Type) -> Option<i128> {
    if !value.is_finite() || value.fract() != 0.0 {
        return None;
    }
    let value = value as i128;
    let fits = match target {
        Type::U8 => (0..=u8::MAX as i128).contains(&value),
        Type::U32 => (0..=u32::MAX as i128).contains(&value),
        Type::I32 => (i32::MIN as i128..=i32::MAX as i128).contains(&value),
        Type::Usize => (0..=usize::MAX as i128).contains(&value),
        _ => false,
    };
    fits.then_some(value)
}

fn unify_numeric_types(left: &Expr, right: &Expr) -> Option<Type> {
    if left.ty == right.ty && left.ty.is_numeric() {
        return Some(left.ty.clone());
    }
    if is_number_literal(left) && right.ty.is_numeric() {
        return Some(right.ty.clone());
    }
    if is_number_literal(right) && left.ty.is_numeric() {
        return Some(left.ty.clone());
    }
    None
}

fn unify_integer_types(left: &Expr, right: &Expr) -> Option<Type> {
    let unified = unify_numeric_types(left, right)?;
    unified.is_integer().then_some(unified)
}

fn unify_equality_types(left: &Expr, right: &Expr) -> Option<Type> {
    if left.ty == right.ty
        && matches!(
            left.ty,
            Type::Bool | Type::Number | Type::U8 | Type::U32 | Type::I32 | Type::Usize
        )
    {
        return Some(left.ty.clone());
    }
    unify_numeric_types(left, right)
}

fn is_number_literal(expression: &Expr) -> bool {
    matches!(expression.kind, ExprKind::Number(_))
}

fn check_string_convertible(expression: &Expr) -> Result<(), Diagnostic> {
    if expression.ty.is_primitive() {
        Ok(())
    } else {
        Err(Diagnostic::new(
            expression.span,
            format!(
                "type `{}` has no primitive `toString()` conversion",
                expression.ty.display_name()
            ),
        ))
    }
}

fn first_diagnostic(mut diagnostics: Vec<Diagnostic>) -> Diagnostic {
    diagnostics.remove(0)
}

fn check_static_array_index(base: &Type, index: &Expr, span: Span) -> Result<(), Diagnostic> {
    if let Type::Array(_, length) = base
        && let ExprKind::IntLiteral(value) = index.kind
        && (value < 0 || value >= *length as i128)
    {
        return Err(Diagnostic::new(
            span,
            format!("index {value} is outside array bounds 0..{length}"),
        ));
    }
    Ok(())
}

pub fn extern_parameter_abi_type(ty: &Type) -> bool {
    if let Type::Record(record) = ty {
        return record.abi_fields_valid;
    }
    matches!(
        ty,
        Type::Bool
            | Type::Number
            | Type::U8
            | Type::U32
            | Type::I32
            | Type::Usize
            | Type::Slice(_)
            | Type::MutSlice(_)
            | Type::String
    ) || matches!(ty, Type::Ptr(_) if !ty.contains_union())
}

pub fn extern_return_abi_type(ty: &Type) -> bool {
    if let Type::Record(record) = ty {
        return record.abi_fields_valid;
    }
    matches!(
        ty,
        Type::Void | Type::Bool | Type::Number | Type::U8 | Type::U32 | Type::I32 | Type::Usize
    ) || matches!(ty, Type::Ptr(_) if !ty.contains_union())
}

fn extern_record_field_abi_type(ty: &Type) -> bool {
    match ty {
        Type::Record(record) => record.abi_fields_valid,
        Type::Bool | Type::Number | Type::U8 | Type::U32 | Type::I32 | Type::Usize => true,
        Type::Ptr(_) => !ty.contains_union(),
        _ => false,
    }
}

fn contains_ptr(ty: &Type) -> bool {
    match ty {
        Type::Ptr(_) => true,
        Type::Record(record) => record.contains_ptr,
        Type::Union(union) => union.contains_ptr,
        _ => false,
    }
}

fn pointer_pointee(ty: &Type) -> Option<&Type> {
    match ty {
        Type::Ptr(pointee) => Some(pointee),
        _ => None,
    }
}

fn expect_intrinsic_arity(
    callee: &str,
    args: &[AstExpr],
    expected: usize,
    span: Span,
) -> Result<(), Diagnostic> {
    if args.len() == expected {
        Ok(())
    } else {
        Err(Diagnostic::new(
            span,
            format!(
                "intrinsic `{callee}` expects {expected} arguments but received {}",
                args.len()
            ),
        ))
    }
}

#[cfg(test)]
mod tests {
    use std::fs;
    use std::sync::atomic::{AtomicU64, Ordering};

    use super::{EntryPolicy, Program, check, check_editor};
    use crate::diagnostic::CompileError;
    use crate::loader::load;

    static NEXT_TEMP: AtomicU64 = AtomicU64::new(0);

    fn check_source(source: &str) -> Result<Program, CompileError> {
        let sequence = NEXT_TEMP.fetch_add(1, Ordering::Relaxed);
        let directory =
            std::env::temp_dir().join(format!("xtsc-switch-{}-{sequence}", std::process::id()));
        fs::create_dir_all(&directory).unwrap();
        let path = directory.join("main.xts");
        fs::write(&path, source).unwrap();
        let unit = match load(&path) {
            Ok(unit) => unit,
            Err(error) => panic!("{}", error.error.render(&error.sources)),
        };
        let result = check(&unit, EntryPolicy::None);
        fs::remove_dir_all(directory).unwrap();
        result
    }

    fn switch_diagnostic(source: &str) -> crate::diagnostic::Diagnostic {
        check_source(source)
            .expect_err("source should fail")
            .diagnostics
            .remove(0)
    }

    #[test]
    fn reuses_unchanged_function_checks_until_the_interface_changes() {
        let sequence = NEXT_TEMP.fetch_add(1, Ordering::Relaxed);
        let directory = std::env::temp_dir().join(format!(
            "xtsc-incremental-{}-{sequence}",
            std::process::id()
        ));
        fs::create_dir_all(&directory).unwrap();
        let path = directory.join("main.xts");
        let source = "fn helper(): i32 { return 1; }\nfn caller(): i32 { return helper(); }\n";
        fs::write(&path, source).unwrap();
        let first_unit = load(&path).unwrap();
        let first = check_editor(&first_unit, None).unwrap();
        assert_eq!(first.reused_functions, 0);
        assert_eq!(first.total_functions, 2);

        fs::write(
            &path,
            "fn helper(): i32 { return 1; }\nfn caller(): i32 { return helper() + 1; }\n",
        )
        .unwrap();
        let second_unit = load(&path).unwrap();
        let second = check_editor(&second_unit, Some(&first.summary)).unwrap();
        assert_eq!(second.reused_functions, 1);

        fs::write(
            &path,
            "fn helper(): u32 { return 1; }\nfn caller(): i32 { return helper() as i32 + 1; }\n",
        )
        .unwrap();
        let third_unit = load(&path).unwrap();
        let third = check_editor(&third_unit, Some(&second.summary)).unwrap();
        assert_eq!(third.reused_functions, 0);
        fs::remove_dir_all(directory).unwrap();
    }

    #[test]
    fn editor_incremental_results_match_full_checks_across_interface_edits() {
        let sequence = NEXT_TEMP.fetch_add(1, Ordering::Relaxed);
        let directory = std::env::temp_dir().join(format!(
            "xtsc-editor-diff-{}-{sequence}",
            std::process::id()
        ));
        fs::create_dir_all(&directory).unwrap();
        let root = directory.join("main.xts");
        let api = directory.join("api.xts");
        let mut previous = None;

        let mut verify = |api_source: &str, root_source: &str| {
            fs::write(&api, api_source).unwrap();
            fs::write(&root, root_source).unwrap();
            let unit = load(&root).unwrap();
            let full = check(&unit, EntryPolicy::None);
            let incremental = check_editor(&unit, previous.as_ref());
            match full {
                Ok(program) => {
                    let incremental =
                        incremental.expect("incremental check should accept valid source");
                    let expected = program.inferred_locals();
                    assert_eq!(incremental.hints.len(), expected.len());
                    for (actual, expected) in incremental.hints.iter().zip(&expected) {
                        assert_eq!(actual.name, expected.name);
                        assert_eq!(actual.name_span.source_id, expected.name_span.source_id);
                        assert_eq!(actual.name_span.start, expected.name_span.start);
                        assert_eq!(actual.name_span.end, expected.name_span.end);
                        assert_eq!(actual.ty.display_name(), expected.ty.display_name());
                    }
                    previous = Some(incremental.summary);
                }
                Err(full) => {
                    let incremental =
                        incremental.expect_err("incremental check should reject invalid source");
                    assert_eq!(incremental.diagnostics.len(), full.diagnostics.len());
                    for (actual, expected) in incremental.diagnostics.iter().zip(&full.diagnostics)
                    {
                        assert_eq!(actual.message, expected.message);
                        assert_eq!(actual.code, expected.code);
                        assert_eq!(actual.span, expected.span);
                    }
                }
            }
        };

        let api_pair = |right: &str, value_body: &str, exported: bool| {
            format!(
                "{}type Pair = {{ left: i32; {right}: i32; }};\nexport fn sum(pair: Pair): i32 {{ {value_body} }}\n",
                if exported { "export " } else { "" },
            )
        };
        let root_pair = |field: &str| {
            format!(
                "import {{ Pair, sum }} from \"./api\";\nfn main(): i32 {{ let pair: Pair = {{ left: 1, {field}: 2 }}; return sum(pair); }}\n",
            )
        };

        verify(
            &api_pair("right", "return pair.left + pair.right;", true),
            &root_pair("right"),
        );
        verify(
            &api_pair("right", "return pair.left + pair.right + 1;", true),
            &root_pair("right"),
        );
        verify(
            &api_pair("other", "return pair.left + pair.other;", true),
            &root_pair("right"),
        );
        verify(
            &api_pair("other", "return pair.left + pair.other;", true),
            &root_pair("other"),
        );
        verify(
            &api_pair("other", "return pair.left + pair.other;", true)
                .replace(
                    "export fn sum",
                    "export fn overload(pair: Pair, extra: i32): i32 { return pair.left + extra; }\nexport fn sum",
                ),
            &root_pair("other"),
        );
        verify(
            &api_pair("other", "return pair.left + pair.other;", false),
            &root_pair("other"),
        );
        fs::remove_dir_all(directory).unwrap();
    }

    #[test]
    fn checks_exhaustive_switch_narrowing_and_exit() {
        let source = r#"
            type Value =
                { kind: "int"; number: u32; }
                | { kind: "text"; text: string; }
                | { kind: "none"; };

            fn read(value: Value): u32 {
                switch (value.kind) {
                    case "int": { return value.number; }
                    case "text": { return 1; }
                    case "none": { return 0; }
                }
            }

            fn fallback(value: Value): u32 {
                switch (value.kind) {
                    case "int": { return value.number; }
                    default: { return 0; }
                }
            }

            fn nested(value: Value): u32 {
                switch (value.kind) {
                    case "int": {
                        switch (value.kind) {
                            case "int": { return value.number; }
                            case "text": { return 1; }
                            case "none": { return 0; }
                        }
                    }
                    default: { return 0; }
                }
            }
        "#;
        check_source(source).unwrap();
    }

    #[test]
    fn rejects_invalid_switch_selectors_and_cases() {
        let mut mutable =
            String::from(r#"type U = { kind: "int"; value: u32; } | { kind: "none"; };"#);
        mutable.push_str(
            r#"
            fn read(): u32 {
                let value: U = { kind: "int", value: 1 };
                switch (value.kind) {
                    case "int": { return value.value; }
                    case "none": { return 0; }
                }
            }
            "#,
        );
        for (source, code, message) in [
            (
                mutable,
                "invalid_switch_selector",
                "switch selector must be a discriminant field of an immutable union local or parameter",
            ),
            (
                r#"type U = { kind: "int"; value: u32; } | { kind: "none"; };
                fn read(value: u32): u32 { switch (value.kind) { default: { return 0; } } }"#
                    .to_owned(),
                "invalid_switch_selector",
                "switch selector must be a discriminant field of an immutable union local or parameter",
            ),
            (
                r#"type U = { kind: "int"; value: u32; } | { kind: "none"; };
                fn read(value: U): u32 { switch (value.value) { default: { return 0; } } }"#
                    .to_owned(),
                "invalid_switch_selector",
                "switch selector must be a discriminant field of an immutable union local or parameter",
            ),
            (
                r#"type U = { kind: "int"; value: u32; } | { kind: "none"; };
                fn read(value: U): u32 {
                    switch (value.kind) {
                        case 1: { return 0; }
                        default: { return 0; }
                    }
                }"#
                .to_owned(),
                "invalid_switch_case",
                "switch case labels must be string literals",
            ),
            (
                r#"type U = { kind: "int"; } | { kind: "none"; };
                fn read(value: U): u32 {
                    switch (value.kind) {
                        case "other": { return 0; }
                        default: { return 0; }
                    }
                }"#
                .to_owned(),
                "unknown_union_tag",
                "unknown union tag",
            ),
            (
                r#"type U = { kind: "int"; } | { kind: "none"; };
                fn read(value: U): u32 {
                    switch (value.kind) {
                        case "int": { return 0; }
                        case "int": { return 0; }
                        case "none": { return 0; }
                    }
                }"#
                .to_owned(),
                "duplicate_switch_case",
                "duplicate switch case label",
            ),
            (
                r#"type U = { kind: "int"; } | { kind: "none"; };
                fn read(value: U): u32 {
                    switch (value.kind) {
                        case "int": { return 0; }
                    }
                }"#
                .to_owned(),
                "non_exhaustive_switch",
                "switch must cover every discriminated-union variant or use a default",
            ),
            (
                r#"type U = { kind: "int"; } | { kind: "none"; };
                fn read(value: U): u32 {
                    switch (value.kind) {
                        case "int": { return 0; }
                        case "none": { return 0; }
                        default: { return 0; }
                    }
                }"#
                .to_owned(),
                "unreachable_switch_default",
                "switch default is unreachable because every variant is covered",
            ),
            (
                r#"type U = { kind: "int"; } | { kind: "none"; };
                fn read(value: U): u32 {
                    switch (value.kind) {
                        default: { return 0; }
                        case "int": { return 0; }
                    }
                }"#
                .to_owned(),
                "invalid_switch_default",
                "switch may have only one default and it must be last",
            ),
            (
                r#"type U = { kind: "int"; } | { kind: "none"; };
                fn read(value: U): u32 {
                    switch (value.kind) {
                        default: { return 0; }
                        default: { return 0; }
                    }
                }"#
                .to_owned(),
                "invalid_switch_default",
                "switch may have only one default and it must be last",
            ),
        ] {
            let diagnostic = switch_diagnostic(&source);
            assert_eq!(diagnostic.code, Some(code), "{source}");
            assert!(
                diagnostic.message.contains(message),
                "{source}: {}",
                diagnostic.message
            );
        }
    }

    #[test]
    fn rejects_break_targeting_a_switch_inside_a_loop() {
        let source = r#"
            type U = { kind: "int"; } | { kind: "none"; };
            fn read(value: U): void {
                while (true) {
                    switch (value.kind) {
                        case "int": { break; }
                        case "none": { return; }
                    }
                }
            }
        "#;
        let diagnostic = switch_diagnostic(source);
        assert_eq!(diagnostic.code, None);
        assert_eq!(diagnostic.message, "`break` is only allowed inside a loop");
    }
}
