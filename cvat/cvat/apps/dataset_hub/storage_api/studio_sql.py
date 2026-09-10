"""Compile a read-only DuckDB SQL subset over dataset-scoped virtual tables.

User SQL never names physical tables. An explicit AST allowlist excludes file,
network, catalog, extension and mutation operations before PostgreSQL execution.
"""

from sqlglot import ErrorLevel, exp, parse
from sqlglot.errors import ParseError, UnsupportedError
from sqlglot.optimizer.scope import traverse_scope

TABLES = frozenset(("data", "train", "val", "test"))
NODES = frozenset("""Select From Table Identifier Column Star Alias Where And Or Not
    EQ NEQ GT GTE LT LTE Like ILike Escape Is Null Boolean In Between Paren Literal
    Order Ordered Limit Offset Distinct Group Having Join TableAlias Subquery With
    CTE Union Intersect Except Neg Add Sub Mul Div Mod Case If Window WindowSpec
    Filter Exists Count Sum Avg Min Max Lower Upper Coalesce Length Contains
    StartsWith EndsWith Trim Round Abs RowNumber Rank DenseRank Nullif""".split())

SCOPED_DATA = """WITH data AS NOT MATERIALIZED (
    SELECT encode(m.image_hash,'hex') AS image,
        m.member->>'original_name' AS file_name,
        m.member->>'original_path' AS path,
        m.split, (m.member->>'width')::integer AS width,
        (m.member->>'height')::integer AS height,
        s.category, s.content AS text
    FROM comparison_members m
    LEFT JOIN annotation_search_members r ON r.index_key=m.index_key AND r.asset_id=m.asset_id
    LEFT JOIN annotation_search_rows s USING(artifact_key,reference)
    WHERE m.index_key=%s
), train AS NOT MATERIALIZED (SELECT * FROM data WHERE split='train'),
val AS NOT MATERIALIZED (SELECT * FROM data WHERE split='val'),
test AS NOT MATERIALIZED (SELECT * FROM data WHERE split='test')
"""


def compile_query(source: str) -> str:
    try:
        statements = parse(source, read="duckdb")
    except ParseError as error:
        raise ValueError(f"SQL không hợp lệ: {error}") from error
    if len(statements) != 1 or not isinstance(statements[0], (exp.Select, exp.Union, exp.Intersect, exp.Except)):
        raise ValueError("Data Studio chỉ chạy một câu SELECT hoặc WITH … SELECT.")
    tree = statements[0]
    nodes = list(tree.walk())
    if len(nodes)>500:
        raise ValueError("Truy vấn quá phức tạp: tối đa 500 thành phần SQL.")
    for node in nodes:
        if type(node).__name__ not in NODES:
            raise ValueError(f"Data Studio chưa hỗ trợ thành phần SQL: {type(node).__name__}.")
        if isinstance(node, exp.With) and node.args.get("recursive"):
            raise ValueError("Data Studio không chạy WITH RECURSIVE.")
        if isinstance(node, exp.Table) and (
            not isinstance(node.this, exp.Identifier) or node.db or node.catalog
        ):
            raise ValueError("Chỉ truy vấn các bảng data, train, val, test của dataset đang chọn.")
        if isinstance(node, exp.Column) and (node.db or node.catalog):
            raise ValueError("Không truy cập schema bên ngoài dataset.")
    for scope in traverse_scope(tree):
        for source_table in scope.sources.values():
            if isinstance(source_table, exp.Table):
                name = source_table.name if source_table.this.args.get("quoted") else source_table.name.lower()
                if name not in TABLES:
                    raise ValueError("Chỉ truy vấn các bảng data, train, val, test của dataset đang chọn.")
    try:
        return tree.sql(dialect="postgres", unsupported_level=ErrorLevel.RAISE, comments=False)
    except UnsupportedError as error:
        raise ValueError(f"Cú pháp DuckDB này chưa được hỗ trợ: {error}") from error
