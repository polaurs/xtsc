use crate::diagnostic::Span;

#[derive(Clone, Debug)]
pub struct Module {
    pub source_id: usize,
    pub items: Vec<Item>,
}

#[derive(Clone, Debug)]
pub enum Item {
    Import(ImportDecl),
    Function(FunctionDecl),
    Type(TypeDecl),
}

impl Item {
    pub fn type_declaration(&self) -> Option<&TypeDecl> {
        match self {
            Self::Type(declaration) => Some(declaration),
            _ => None,
        }
    }
}

#[derive(Clone, Debug)]
pub struct TypeDecl {
    pub name: String,
    pub kind: TypeDeclKind,
    pub exported: bool,
    pub span: Span,
}

#[derive(Clone, Debug)]
pub enum TypeDeclKind {
    Record(Vec<TypeField>),
    Union(Vec<Vec<TypeField>>),
}

#[derive(Clone, Debug)]
pub struct TypeField {
    pub name: String,
    pub ty: TypeFieldType,
    pub readonly: bool,
    pub span: Span,
}

#[derive(Clone, Debug)]
pub enum TypeFieldType {
    Named(TypeRef),
    Tag(TagValue),
}

#[derive(Clone, Debug, Eq, Hash, Ord, PartialEq, PartialOrd)]
pub enum TagValue {
    String(String),
    Bool(bool),
}

impl std::fmt::Display for TagValue {
    fn fmt(&self, output: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::String(value) => output.write_str(value),
            Self::Bool(value) => value.fmt(output),
        }
    }
}

impl TagValue {
    pub fn from_literal(expression: &ExprKind) -> Option<Self> {
        match expression {
            ExprKind::String(value) => Some(Self::String(value.clone())),
            ExprKind::Bool(value) => Some(Self::Bool(*value)),
            _ => None,
        }
    }
}

#[derive(Clone, Debug)]
pub struct ImportDecl {
    pub bindings: ImportBindings,
    pub module: String,
    pub module_span: Span,
    pub span: Span,
    pub target: Option<usize>,
}

#[derive(Clone, Debug)]
pub enum ImportBindings {
    Named(Vec<ImportName>),
    Namespace(ImportName),
}

impl ImportBindings {
    pub fn names(&self) -> &[ImportName] {
        match self {
            Self::Named(names) => names,
            Self::Namespace(name) => std::slice::from_ref(name),
        }
    }
}

#[derive(Clone, Debug)]
pub struct ImportName {
    pub name: String,
    pub span: Span,
}

#[derive(Clone, Debug)]
pub struct FunctionDecl {
    pub name: String,
    pub name_span: Span,
    pub params: Vec<Param>,
    pub return_type: TypeRef,
    pub body: Option<Block>,
    pub exported: bool,
    pub external: bool,
    pub link_name: Option<String>,
    pub span: Span,
}

#[derive(Clone, Debug)]
pub struct Param {
    pub name: String,
    pub ty: TypeRef,
    pub span: Span,
}

#[derive(Clone, Debug)]
pub struct TypeRef {
    pub name: String,
    pub args: Vec<TypeArg>,
    pub span: Span,
}

#[derive(Clone, Debug)]
pub enum TypeArg {
    Type(TypeRef),
    Const(u64),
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
    VarDecl(VarDecl),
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
    },
    While {
        condition: Expr,
        body: Box<Stmt>,
    },
    For {
        init: Option<Box<Stmt>>,
        condition: Option<Expr>,
        update: Option<Box<Stmt>>,
        body: Box<Stmt>,
    },
    Block(Block),
    Unsafe(Block),
    Expr(Expr),
    Assign {
        target: Expr,
        value: Expr,
    },
    IncDec {
        target: Expr,
        delta: i32,
    },
}

#[derive(Clone, Debug)]
pub struct SwitchArm {
    pub label: Option<Expr>,
    pub body: Block,
    pub span: Span,
}

#[derive(Clone, Debug)]
pub struct VarDecl {
    pub name: String,
    pub name_span: Span,
    pub mutable: bool,
    pub ty: Option<TypeRef>,
    pub init: Option<Expr>,
}

#[derive(Clone, Debug)]
pub struct Expr {
    pub kind: ExprKind,
    pub span: Span,
}

#[derive(Clone, Debug)]
pub enum ExprKind {
    Number(f64),
    String(String),
    Template(Vec<Expr>),
    Bool(bool),
    Ident(String),
    Array(Vec<Expr>),
    Record(Vec<(String, Expr)>),
    Cast {
        value: Box<Expr>,
        ty: TypeRef,
    },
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
        callee: Box<Expr>,
        args: Vec<Expr>,
    },
    Index {
        base: Box<Expr>,
        index: Box<Expr>,
    },
    Member {
        base: Box<Expr>,
        name: String,
        name_span: Span,
    },
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum UnaryOp {
    Negate,
    Not,
    BitNot,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum BinaryOp {
    Add,
    Subtract,
    Multiply,
    Divide,
    Remainder,
    ShiftLeft,
    ShiftRight,
    BitAnd,
    BitXor,
    BitOr,
    Less,
    LessEqual,
    Greater,
    GreaterEqual,
    Equal,
    NotEqual,
    LogicalAnd,
    LogicalOr,
}
