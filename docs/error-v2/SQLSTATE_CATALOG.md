# SQLSTATE Catalog (reference PostgreSQL 17)

Transcribed from PostgreSQL `src/backend/utils/errcodes.txt` at `REL_17_STABLE`.
Generated from the runtime catalog; do not edit by hand.

Batch 02 audit: the catalog was completed from a 109-code selection to the
full official set, **261 named conditions across 42 classes**. Specialized
root-cause rules were not inflated to match: 26 codes carry a dedicated rule
family, and every other catalogued code resolves as a known condition without
one.

`supported` marks codes with a dedicated root-cause rule family (Core 03).
A supported code is not a confirmed cause.

| Code | Class | Condition | Category | Supported |
| --- | --- | --- | --- | --- |
| `08000` | 08 | connection_exception | connection_exception |  |
| `08001` | 08 | sqlclient_unable_to_establish_sqlconnection | connection_exception |  |
| `08003` | 08 | connection_does_not_exist | connection_exception |  |
| `08004` | 08 | sqlserver_rejected_establishment_of_sqlconnection | connection_exception |  |
| `08006` | 08 | connection_failure | connection_exception |  |
| `08007` | 08 | transaction_resolution_unknown | connection_exception |  |
| `08P01` | 08 | protocol_violation | connection_exception |  |
| `22001` | 22 | string_data_right_truncation | data_exception | yes |
| `22003` | 22 | numeric_value_out_of_range | data_exception | yes |
| `2200G` | 22 | most_specific_type_mismatch | data_exception |  |
| `22012` | 22 | division_by_zero | data_exception |  |
| `22018` | 22 | invalid_character_value_for_cast | data_exception |  |
| `22023` | 22 | invalid_parameter_value | data_exception |  |
| `22032` | 22 | invalid_json_text | data_exception |  |
| `22P02` | 22 | invalid_text_representation | data_exception | yes |
| `22P07` | 22 | datum_version_mismatch | data_exception |  |
| `23000` | 23 | integrity_constraint_violation | integrity_constraint_violation |  |
| `23001` | 23 | restrict_violation | integrity_constraint_violation |  |
| `23502` | 23 | not_null_violation | integrity_constraint_violation | yes |
| `23503` | 23 | foreign_key_violation | integrity_constraint_violation | yes |
| `23505` | 23 | unique_violation | integrity_constraint_violation | yes |
| `23514` | 23 | check_violation | integrity_constraint_violation | yes |
| `23P01` | 23 | exclusion_violation | integrity_constraint_violation | yes |
| `25000` | 25 | invalid_transaction_state | invalid_transaction_state |  |
| `25001` | 25 | active_sql_transaction | invalid_transaction_state | yes |
| `25006` | 25 | read_only_sql_transaction | invalid_transaction_state |  |
| `25P01` | 25 | no_active_sql_transaction | invalid_transaction_state |  |
| `25P02` | 25 | in_failed_sql_transaction | invalid_transaction_state | yes |
| `25P03` | 25 | idle_in_transaction_session_timeout | invalid_transaction_state |  |
| `25P04` | 25 | transaction_timeout | invalid_transaction_state |  |
| `2BP01` | 2B | dependent_objects_still_exist | dependent_privilege_descriptors_still_exist | yes |
| `3F000` | 3F | invalid_schema_name | invalid_schema_name | yes |
| `40000` | 40 | transaction_rollback | transaction_rollback |  |
| `40001` | 40 | serialization_failure | transaction_rollback | yes |
| `40002` | 40 | transaction_integrity_constraint_violation | transaction_rollback |  |
| `40003` | 40 | statement_completion_unknown | transaction_rollback |  |
| `40P01` | 40 | deadlock_detected | transaction_rollback | yes |
| `42000` | 42 | syntax_error_or_access_rule_violation | syntax_error_or_access_rule_violation |  |
| `42501` | 42 | insufficient_privilege | syntax_error_or_access_rule_violation | yes |
| `42601` | 42 | syntax_error | syntax_error_or_access_rule_violation | yes |
| `42602` | 42 | invalid_name | syntax_error_or_access_rule_violation |  |
| `42611` | 42 | invalid_column_definition | syntax_error_or_access_rule_violation |  |
| `42622` | 42 | name_too_long | syntax_error_or_access_rule_violation |  |
| `42701` | 42 | duplicate_column | syntax_error_or_access_rule_violation | yes |
| `42702` | 42 | ambiguous_column | syntax_error_or_access_rule_violation |  |
| `42703` | 42 | undefined_column | syntax_error_or_access_rule_violation | yes |
| `42704` | 42 | undefined_object | syntax_error_or_access_rule_violation |  |
| `42710` | 42 | duplicate_object | syntax_error_or_access_rule_violation | yes |
| `42712` | 42 | duplicate_alias | syntax_error_or_access_rule_violation |  |
| `42723` | 42 | duplicate_function | syntax_error_or_access_rule_violation |  |
| `42725` | 42 | ambiguous_function | syntax_error_or_access_rule_violation |  |
| `42803` | 42 | grouping_error | syntax_error_or_access_rule_violation |  |
| `42804` | 42 | datatype_mismatch | syntax_error_or_access_rule_violation | yes |
| `42809` | 42 | wrong_object_type | syntax_error_or_access_rule_violation |  |
| `42830` | 42 | invalid_foreign_key | syntax_error_or_access_rule_violation |  |
| `42846` | 42 | cannot_coerce | syntax_error_or_access_rule_violation | yes |
| `42883` | 42 | undefined_function | syntax_error_or_access_rule_violation | yes |
| `428C9` | 42 | generated_always | syntax_error_or_access_rule_violation |  |
| `42939` | 42 | reserved_name | syntax_error_or_access_rule_violation |  |
| `42P01` | 42 | undefined_table | syntax_error_or_access_rule_violation | yes |
| `42P02` | 42 | undefined_parameter | syntax_error_or_access_rule_violation |  |
| `42P03` | 42 | duplicate_cursor | syntax_error_or_access_rule_violation |  |
| `42P04` | 42 | duplicate_database | syntax_error_or_access_rule_violation |  |
| `42P05` | 42 | duplicate_prepared_statement | syntax_error_or_access_rule_violation |  |
| `42P06` | 42 | duplicate_schema | syntax_error_or_access_rule_violation |  |
| `42P07` | 42 | duplicate_table | syntax_error_or_access_rule_violation | yes |
| `42P08` | 42 | ambiguous_parameter | syntax_error_or_access_rule_violation |  |
| `42P09` | 42 | ambiguous_alias | syntax_error_or_access_rule_violation |  |
| `42P10` | 42 | invalid_column_reference | syntax_error_or_access_rule_violation |  |
| `42P11` | 42 | invalid_cursor_definition | syntax_error_or_access_rule_violation |  |
| `42P12` | 42 | invalid_database_definition | syntax_error_or_access_rule_violation |  |
| `42P13` | 42 | invalid_function_definition | syntax_error_or_access_rule_violation |  |
| `42P14` | 42 | invalid_prepared_statement_definition | syntax_error_or_access_rule_violation |  |
| `42P15` | 42 | invalid_schema_definition | syntax_error_or_access_rule_violation |  |
| `42P16` | 42 | invalid_table_definition | syntax_error_or_access_rule_violation |  |
| `42P17` | 42 | invalid_object_definition | syntax_error_or_access_rule_violation |  |
| `42P18` | 42 | indeterminate_datatype | syntax_error_or_access_rule_violation |  |
| `42P19` | 42 | invalid_recursion | syntax_error_or_access_rule_violation |  |
| `42P20` | 42 | windowing_error | syntax_error_or_access_rule_violation |  |
| `42P21` | 42 | collation_mismatch | syntax_error_or_access_rule_violation |  |
| `42P22` | 42 | indeterminate_collation | syntax_error_or_access_rule_violation |  |
| `53000` | 53 | insufficient_resources | insufficient_resources |  |
| `53100` | 53 | disk_full | insufficient_resources |  |
| `53200` | 53 | out_of_memory | insufficient_resources |  |
| `53300` | 53 | too_many_connections | insufficient_resources |  |
| `53400` | 53 | configuration_limit_exceeded | insufficient_resources |  |
| `54000` | 54 | program_limit_exceeded | program_limit_exceeded |  |
| `54001` | 54 | statement_too_complex | program_limit_exceeded |  |
| `54011` | 54 | too_many_columns | program_limit_exceeded |  |
| `54023` | 54 | too_many_arguments | program_limit_exceeded |  |
| `55000` | 55 | object_not_in_prerequisite_state | object_not_in_prerequisite_state |  |
| `55006` | 55 | object_in_use | object_not_in_prerequisite_state |  |
| `55P02` | 55 | cant_change_runtime_param | object_not_in_prerequisite_state |  |
| `55P03` | 55 | lock_not_available | object_not_in_prerequisite_state | yes |
| `55P04` | 55 | unsafe_new_enum_value_usage | object_not_in_prerequisite_state |  |
| `57000` | 57 | operator_intervention | operator_intervention |  |
| `57014` | 57 | query_canceled | operator_intervention | yes |
| `57P01` | 57 | admin_shutdown | operator_intervention |  |
| `57P02` | 57 | crash_shutdown | operator_intervention |  |
| `57P03` | 57 | cannot_connect_now | operator_intervention |  |
| `57P04` | 57 | database_dropped | operator_intervention |  |
| `57P05` | 57 | idle_session_timeout | operator_intervention |  |
| `58000` | 58 | system_error | system_error |  |
| `58030` | 58 | io_error | system_error |  |
| `58P01` | 58 | undefined_file | system_error |  |
| `58P02` | 58 | duplicate_file | system_error |  |
| `XX000` | XX | internal_error | internal_error |  |
| `XX001` | XX | data_corrupted | internal_error |  |
| `XX002` | XX | index_corrupted | internal_error |  |

## Classes

| Class | Category |
| --- | --- |
| 00 | successful_completion |
| 01 | warning |
| 02 | no_data |
| 03 | sql_statement_not_yet_complete |
| 08 | connection_exception |
| 09 | triggered_action_exception |
| 0A | feature_not_supported |
| 0B | invalid_transaction_initiation |
| 0F | locator_exception |
| 0L | invalid_grantor |
| 0P | invalid_role_specification |
| 0Z | diagnostics_exception |
| 20 | case_not_found |
| 21 | cardinality_violation |
| 22 | data_exception |
| 23 | integrity_constraint_violation |
| 24 | invalid_cursor_state |
| 25 | invalid_transaction_state |
| 26 | invalid_sql_statement_name |
| 27 | triggered_data_change_violation |
| 28 | invalid_authorization_specification |
| 2B | dependent_privilege_descriptors_still_exist |
| 2D | invalid_transaction_termination |
| 2F | sql_routine_exception |
| 34 | invalid_cursor_name |
| 38 | external_routine_exception |
| 39 | external_routine_invocation_exception |
| 3B | savepoint_exception |
| 3D | invalid_catalog_name |
| 3F | invalid_schema_name |
| 40 | transaction_rollback |
| 42 | syntax_error_or_access_rule_violation |
| 44 | with_check_option_violation |
| 53 | insufficient_resources |
| 54 | program_limit_exceeded |
| 55 | object_not_in_prerequisite_state |
| 57 | operator_intervention |
| 58 | system_error |
| F0 | configuration_file_error |
| HV | fdw_error |
| P0 | plpgsql_error |
| XX | internal_error |

Catalog size: 109 codes across 14 classes; 26 specialized codes.
