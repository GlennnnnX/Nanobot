"""Narrow DuckDB 2.0.1 SELECT subset for offline replay in a restricted child process.

No raw statement can bind until it has passed the native parser and the checks below.
Use only on the frozen local evaluation in a disposable process, never as a public service.
"""
import json,re
import duckdb

OPTIONS=dict(threads=1,memory_limit="256MB",max_temp_directory_size="0B",
             python_enable_replacements=False,autoinstall_known_extensions=False,
             autoload_known_extensions=False,enable_external_access=False,
             preserve_insertion_order=True,max_expression_depth=200)

FUNCTIONS=set("""% * + - / // ^ || ~~ !~~ ~~* !~~* abs acos asin atan atan2 avg ceil ceiling
coalesce concat concat_ws corr cos count count_star count_if countif covar_pop covar_samp
cume_dist date date_add date_diff date_part date_sub date_trunc datediff datepart datetrunc
day dayname dayofmonth dayofweek dayofyear dense_rank dow doy epoch error exp extract
filter first first_value floor generate_series greatest hour if ifnull isfinite isinf isnan isodow
lag last last_day last_value lcm lead least left length len list list_reduce ln log log10 lower ltrim
mad make_date make_interval make_timestamp max max_by mean median min min_by minute mode month monthname
nth_value ntile nullif percent_rank percentile_cont percentile_disc position pow power product
quantile quantile_cont quantile_disc quarter range rank regexp_extract regexp_replace regexp_matches
regr_avgx regr_avgy regr_count regr_intercept regr_r2 regr_slope regr_sxx regr_sxy regr_syy
replace right round row row_number rtrim second sign sin split_part sqrt stddev stddev_pop
stddev_samp strftime strptime substr substring sum to_days to_hours to_minutes to_months
to_seconds to_timestamp to_weeks to_years trim trunc try_strptime upper var_pop var_samp variance
week weekday weekofyear year yearweek bool_or bool_and arg_min arg_max any_value starts_with ends_with
contains strlen string_split string_agg typeof""".split())
DATATYPES=set("""BIGINT BOOLEAN DATE DECIMAL DOUBLE FLOAT HUGEINT INTEGER INTERVAL REAL SMALLINT
TIME TIMESTAMP TIMESTAMP_S TIMESTAMP_MS TIMESTAMP_NS TINYINT UBIGINT UINTEGER VARCHAR""".split())
KINDS=set("""BASE_TABLE EMPTY EXPRESSION_LIST JOIN SUBQUERY TABLE_FUNCTION SELECT_NODE SET_OPERATION_NODE""".split())
CLASSES=set("""BETWEEN CASE CAST COLUMN_REF COMPARISON CONJUNCTION CONSTANT FUNCTION LAMBDA
OPERATOR STAR SUBQUERY TYPE WINDOW""".split())
RESERVED=set("""current_date current_time current_timestamp current_schema current_catalog current_user
session_user system_user user localtime localtimestamp rowid""".split())
NAME=re.compile(r"[A-Za-z_][A-Za-z_0-9]*")

class Unsupported(ValueError):
    pass

def require(ok,why):
    if not ok:raise Unsupported(why)

def extract(record):
    if record["reply"]["finish"]!="stop":raise Unsupported("truncated")
    s=record["final"].strip()
    if s.casefold()in ("","null","null;"):raise Unsupported("abstain")
    fence=re.fullmatch(r"\x60{3}(?:sql|duckdb)?\s*\n(.*?)\n?\x60{3}",s,re.I|re.S)
    return (fence[1]if fence else s).strip()

def walk(obj):
    if isinstance(obj,dict):
        yield obj
        for v in obj.values():yield from walk(v)
    if isinstance(obj,list):
        for v in obj:yield from walk(v)

def inputs(d,aliases=frozenset()):
    if type(d)is list:
        for x in d:yield from inputs(x,aliases)
    if type(d)is not dict:return
    if d.get("type")=="BASE_TABLE":
        t=d["table_name"].lower()
        if t not in aliases:yield t
    for e in d.get("cte_map",{}).get("map",[]):
        yield from inputs(e["value"],aliases)
        aliases=aliases|{e["key"].lower()}
    for k,x in d.items():
        if k!="cte_map":yield from inputs(x,aliases)

def guard(db,stmt,tables):
    require(len(stmt.encode())<=32768 and "\0"not in stmt,"length")
    doc=json.loads(db.execute("select json_serialize_sql(?)",[stmt]).fetchone()[0])
    require(not doc["error"],"parse")
    require(len(doc["statements"])==1,"statements")
    root=doc["statements"][0]["node"]
    require(root["type"]in ("SELECT_NODE","SET_OPERATION_NODE"),"statement")
    for d in walk(root):
        for e in d.get('cte_map',{}).get('map',[]):
            require(NAME.fullmatch(e['key']),'cte')
        typ=d.get("type","")
        if "class"in d:require(d["class"]in CLASSES,"expression")
        if "cte_map"in d or "column_name_alias"in d or "sample"in d:
            require(typ in KINDS,"shape")
        require(not d.get("sample") and not d.get("at_clause"),"sampling")
        require(not any(d.get(k)for k in ("schema","catalog","schema_name","catalog_name")),"qualified")
        if typ=="BASE_TABLE":
            name=d["table_name"].lower()
            require(NAME.fullmatch(name)and not name.startswith(("duckdb_","pg_","sqlite_")),"table")
        if "column_names"in d:
            require(not RESERVED.intersection(x.lower()for x in d["column_names"]),"special")
        if "type_name"in d:require(d["type_name"].upper()in DATATYPES,"cast")
        if typ=="TABLE_FUNCTION":
            require(d["function"].get("function_name","").lower()in {"range","generate_series"},"table_function")
        if "function_name"in d:
            f=d["function_name"].lower()
            require(f in FUNCTIONS,"function")
            if f in ("range","generate_series"):
                args=[a["expression"].get("literal",{})for a in d["arguments"]]
                require(1<=len(args)<=3 and all(x.get("kind")=="INTEGER"and
                    x["text"].isdigit() and int(x["text"])<=120 for x in args),"series")
    names=set(inputs(root))
    require(names<=set(tables),"unavailable")
    return sorted(names)
