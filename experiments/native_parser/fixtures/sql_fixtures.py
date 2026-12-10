# Fixtures for the Native Parser feasibility PoC.
#
# Each fixture is (name, sql). They are synthetic and original: none is copied
# from pglast, libpg_query's test suite, or any GPL source. They target the AST
# node classes the six Migrivex engines consume (see tests/test_ast_coverage.py),
# plus the byte-offset / Unicode / quoting edge cases the spec requires.
#
# The same inputs run through:
#   * libpg_query 17-6.2.5 via bindings/pg_native.py (the candidate), and
#   * pglast 7.24 via pglast.parser.parse_sql_json (the reference),
# and their JSON output must be byte-identical.

FIXTURES = [
    # ---- DDL: tables, schemas, types, sequences, extensions, enums ----
    ("create_table_simple", "CREATE TABLE public.a (id integer PRIMARY KEY);"),
    ("create_table_full", """
        CREATE TABLE app.orders (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            user_id bigint NOT NULL REFERENCES app.users(id) ON DELETE CASCADE,
            total numeric(12,2) NOT NULL DEFAULT 0,
            status text DEFAULT 'new',
            created_at timestamptz DEFAULT now(),
            CONSTRAINT orders_total_positive CHECK (total >= 0),
            UNIQUE (user_id, created_at)
        );
    """),
    ("create_table_as", "CREATE TABLE app.report AS SELECT id, total FROM app.orders;"),
    ("create_index", "CREATE INDEX idx_orders_user ON app.orders USING btree (user_id);"),
    ("create_schema", "CREATE SCHEMA app AUTHORIZATION migrivex;"),
    ("create_sequence", "CREATE SEQUENCE app.order_seq START WITH 1 INCREMENT BY 1;"),
    ("create_extension", "CREATE EXTENSION IF NOT EXISTS pgcrypto;"),
    ("create_enum", "CREATE TYPE app.status AS ENUM ('new', 'paid', 'shipped');"),
    ("create_view", "CREATE VIEW app.v_active AS SELECT * FROM app.orders WHERE status = 'new';"),
    ("create_function", """
        CREATE FUNCTION app.touch() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN NEW.created_at := now(); RETURN NEW; END;
        $$;
    """),
    ("create_trigger", """
        CREATE TRIGGER trg_touch BEFORE INSERT ON app.orders
        FOR EACH ROW EXECUTE FUNCTION app.touch();
    """),
    # ---- Alter / drop / rename ----
    ("alter_table", "ALTER TABLE app.orders ADD COLUMN note text, DROP COLUMN status;"),
    ("rename", "ALTER TABLE app.orders RENAME COLUMN note TO comment;"),
    ("drop", "DROP TABLE IF EXISTS app.report, app.v_active;"),
    ("truncate", "TRUNCATE app.orders RESTART IDENTITY CASCADE;"),
    # ---- Security objects (engine 03) ----
    ("create_policy", """
        CREATE POLICY orders_owner ON app.orders
        FOR SELECT USING (user_id = current_setting('app.uid')::bigint);
    """),
    ("alter_policy", "ALTER POLICY orders_owner ON app.orders TO app_reader;"),
    ("grant", "GRANT SELECT, INSERT ON app.orders TO app_reader;"),
    ("grant_role", "GRANT app_reader TO migrivex;"),
    # ---- DML ----
    ("insert", "INSERT INTO app.orders (user_id, total) VALUES (1, 10.00), (2, 20.00);"),
    ("update", "UPDATE app.orders SET total = total + 1 WHERE id = 1;"),
    ("delete", "DELETE FROM app.orders WHERE status = 'paid';"),
    ("select_cte", "WITH recent AS (SELECT * FROM app.orders LIMIT 10) SELECT * FROM recent;"),
    # ---- Maintenance / transaction ----
    ("vacuum", "VACUUM (ANALYZE) app.orders;"),
    ("reindex", "REINDEX TABLE app.orders;"),
    ("refresh_matview", "REFRESH MATERIALIZED VIEW app.mv_orders;"),
    ("lock", "LOCK TABLE app.orders IN ACCESS EXCLUSIVE MODE;"),
    ("transaction", "BEGIN; SELECT 1; COMMIT;"),
    # ---- Byte-offset / quoting / Unicode edge cases ----
    ("quoted_identifiers", 'CREATE TABLE "schema with space"."Table ""Q""" (id int);'),
    ("unicode_string", "INSERT INTO app.notes (body) VALUES ('olá — 日本語 — 🚀');"),
    ("dollar_quoted", "CREATE FUNCTION f() RETURNS text AS $tag$ SELECT 'x'; $tag$ LANGUAGE sql;"),
    ("multi_statement_offsets", "SELECT 1;\n  SELECT 2;\n\tSELECT 3;"),
    ("comments_and_locations", "-- leading\nSELECT /* mid */ 1; -- trailing"),
    ("numeric_and_cast", "SELECT 1.5::numeric(5,2), 'x'::varchar(10), 2^10;"),
]


#: AST node classes the six engines consume (from the Phase 01 audit of
#: src/sql_toolkit/**). Each maps to a fixture above or a targeted SQL below.
AST_CLASSES = [
    "CreateStmt", "CreateTableAsStmt", "ViewStmt", "CreatePolicyStmt",
    "AlterPolicyStmt", "DropStmt", "AlterTableStmt", "IndexStmt", "GrantStmt",
    "Boolean", "RenameStmt", "CreateFunctionStmt", "RangeVar",
    "CreateSchemaStmt", "VariableSetStmt", "ObjectWithArgs", "Node",
    "CreateTrigStmt", "AccessPriv", "UpdateStmt", "TypeName", "TruncateStmt",
    "TransactionStmt", "DeleteStmt", "CreateSeqStmt", "CreateExtensionStmt",
    "CreateEnumStmt", "WithClause", "VacuumStmt", "TypeCast", "SelectStmt",
    "RoleSpec", "ReindexStmt", "RefreshMatViewStmt", "LockStmt", "InsertStmt",
    "GrantRoleStmt", "ColumnDef", "Constraint", "String",
]

#: SQL chosen to exercise each class above, where a general fixture does not.
CLASS_PROBES = {
    "VariableSetStmt": "SET search_path TO app, public;",
    "AccessPriv": "GRANT SELECT ON ALL TABLES IN SCHEMA app TO reader;",
    "ObjectWithArgs": "DROP FUNCTION app.touch();",
    "Boolean": "CREATE POLICY p ON t USING (true);",
}
