import os
import datetime as dt
import pandas as pd
import plotly.express as px
import streamlit as st
from dotenv import load_dotenv

from sqlalchemy import create_engine, text
from pymongo import MongoClient

load_dotenv()

#Postgres schema helper
PG_SCHEMA = os.getenv("PG_SCHEMA", "public")   # CHANGE: "public" to your own schema name
def qualify(sql: str) -> str:
    # Replace occurrences of {S}.<table> with <schema>.<table>
    return sql.replace("{S}.", f"{PG_SCHEMA}.")

# CONFIG: Postgres and Mongo Queries
CONFIG = {
    "postgres": {
        "enabled": True,
        "uri": os.getenv("PG_URI", "postgresql+psycopg2://postgres:password@localhost:5432/postgres"),  # Will read from your .env file
        "queries": {
            # ==================================================
            # User 1: Student
            # ==================================================
            "Student: View My Recent Trip History (Table)": {
                "sql": """
                    SELECT TripID, StartTime, EndTime, Cost, VehicleID
                    FROM {S}.Trips
                    WHERE StudentID = :student_id
                    ORDER BY StartTime DESC
                    LIMIT 20;
                """,
                "chart": {"type": "table"},
                "tags": ["Student"],
                "params": ["student_id"]
            },
            "Student: My Total Spending (Last N Days)": {
                "sql": """
                    SELECT SUM(Cost) AS "TotalSpent"
                    FROM {S}.Trips
                    WHERE StudentID = :student_id 
                      AND StartTime >= NOW() - (:days || ' days')::interval;
                """,
                "chart": {"type": "table"},
                "tags": ["Student"],
                "params": ["student_id", "days"]
            },
            "Student: My Most Used Vehicle Types (Pie)": {
                "sql": """
                    SELECT 
                        v.VehicleType, 
                        COUNT(t.TripID) AS "TripCount"
                    FROM {S}.Trips t
                    JOIN {S}.Vehicles v ON t.VehicleID = v.VehicleID
                    WHERE t.StudentID = :student_id
                    GROUP BY v.VehicleType;
                """,
                "chart": {"type": "pie", "names": "vehicletype", "values": "TripCount"},
                "tags": ["Student"],
                "params": ["student_id"]
            },

            # ==================================================
            # User 2: Administrator
            # ==================================================
            "Admin: Count Vehicles by Type (Bar)": {
                "sql": """
                    SELECT VehicleType, COUNT(*) AS "NumberOfVehicles"
                    FROM {S}.Vehicles
                    GROUP BY VehicleType;
                """,
                "chart": {"type": "bar", "x": "vehicletype", "y": "NumberOfVehicles"},
                "tags": ["Administrator"],
                "params": []
            },
            "Admin: Top 10 Most Active Students (Bar)": {
                "sql": """
                    SELECT
                        s.FirstName || ' ' || s.LastName AS "StudentName",
                        COUNT(t.TripID) AS "TotalTrips"
                    FROM {S}.Students s
                    JOIN {S}.Trips t ON s.StudentID = t.StudentID
                    GROUP BY s.StudentID, "StudentName"
                    ORDER BY "TotalTrips" DESC
                    LIMIT 10;
                """,
                "chart": {"type": "bar", "x": "StudentName", "y": "TotalTrips"},
                "tags": ["Administrator"],
                "params": []
            },
            "Admin: Total Revenue (Last N Days) (Line)": {
                "sql": """
                    SELECT 
                        StartTime::date AS trip_date, 
                        SUM(Cost) AS "TotalRevenue"
                    FROM {S}.Trips
                    WHERE StartTime >= NOW() - (:days || ' days')::interval
                    GROUP BY trip_date
                    ORDER BY trip_date ASC;
                """,
                "chart": {"type": "line", "x": "trip_date", "y": "TotalRevenue"},
                "tags": ["Administrator"],
                "params": ["days"]
            },
            "Admin: List Suspended Student Accounts (Table)": {
                "sql": """
                    SELECT StudentID, FirstName, LastName, Email, RegistrationDate
                    FROM {S}.Students
                    WHERE AccountStatus = 'Suspended'
                    ORDER BY RegistrationDate DESC;
                """,
                "chart": {"type": "table"},
                "tags": ["Administrator"],
                "params": []
            },

            # ==================================================
            # User 3: Maintenance Staff
            # ==================================================
            "Maint. Staff: List Vehicles Needing Maintenance (Table)": {
                "sql": """
                    SELECT VehicleID, VehicleType, Status, AcquisitionDate, BatteryPercentage
                    FROM {S}.Vehicles
                    WHERE Status = 'Maintenance' OR Status = 'In-Use';
                """,
                "chart": {"type": "table"},
                "tags": ["Maintenance Staff"],
                "params": []
            },
            "Maint. Staff: Maintenance History for a Vehicle (Table)": {
                "sql": """
                    SELECT m.MaintenanceDate, m.MaintenanceType, m.Description, s.FirstName AS "StaffName"
                    FROM {S}.MaintenanceRecords m
                    JOIN {S}.Staff s ON m.StaffID = s.StaffID
                    WHERE m.VehicleID = :vehicle_id
                    ORDER BY m.MaintenanceDate DESC;
                """,
                "chart": {"type": "table"},
                "tags": ["Maintenance Staff"],
                "params": ["vehicle_id"]
            }
        }
    },

    "mongo": {
        "enabled": True,
        "uri": os.getenv("MONGO_URI", "mongodb://localhost:27017"),  # Will read from the .env file
        "db_name": os.getenv("MONGO_DB", "smart_campus_transport_nosql"), # Will read from the .env file
        
        "queries": {
            # ==================================================
            # User 1: Student
            # ==================================================
            "Student: Live Vehicle Locations (Table)": {
                "collection": "vehicle_telemetry_ts",
                "aggregate": [
                    { "$sort": { "ts": -1 } },
                    { "$group": {
                        "_id": "$meta.vehicleID",
                        "doc": { "$first": "$$ROOT" }
                    }},
                    { "$replaceRoot": { "newRoot": "$doc" } },
                    { "$project": {
                        "_id": 0,
                        "vehicleID": "$meta.vehicleID",
                        "last_seen": "$ts",
                        "location": "$location.coordinates",
                        "battery": "$batteryPct"
                    }},
                    { "$limit": 50 }
                ],
                "chart": {"type": "table"},
                "tags": ["Student", "Administrator"] # Both can use this
            },

            

            # ==================================================
            # User 2: Administrator
            # ==================================================
            "Admin: Busiest Vehicles (Last 7 Days) (Bar)": {
                "collection": "vehicle_telemetry_ts",
                "aggregate": [
                    {
                        "$match": {
                            "ts": {"$gte": dt.datetime.utcnow() - dt.timedelta(days=7)}
                        }
                    },
                    {
                        "$group": {
                            "_id": "$meta.vehicleID",
                            "eventCount": { "$sum": 1 }
                        }
                    },
                    { "$sort": { "eventCount": -1 } },
                    { "$limit": 10 }
                ],
                "chart": {"type": "bar", "x": "_id", "y": "eventCount"},
                "tags": ["Administrator"]
            },
            
            
            # ==================================================
            # User 3: Maintenance Staff
            # ==================================================
            "Maint. Staff: Fleet Battery Status Distribution (Pie)": {
                "collection": "vehicle_telemetry_ts",
                "aggregate": [
                    { "$sort": { "ts": -1 } },
                    { "$group": {
                        "_id": "$meta.vehicleID",
                        "latestBattery": { "$first": "$batteryPct" }
                    }},
                    { "$project": {
                        "_id": 0,
                        "vehicleID": "$_id",
                        "batteryPct": "$latestBattery",
                        "status_bucket": {
                            "$switch": {
                                "branches": [
                                    { "case": { "$gte": [ "$latestBattery", 80 ] }, "then": "80-100% (Good)" },
                                    { "case": { "$gte": [ "$latestBattery", 40 ] }, "then": "40-79% (Medium)" },
                                    { "case": { "$lt": [ "$latestBattery", 40 ] }, "then": "<40% (Low)" }
                                ],
                                "default": "Unknown"
                            }
                        }
                    }},
                    { "$group": {
                        "_id": "$status_bucket",
                        "count": { "$sum": 1 }
                    }}
                ],
                "chart": {"type": "pie", "names": "_id", "values": "count"},
                "tags": ["Maintenance Staff"]
            },
            "Maint. Staff: Vehicles Not Reporting (Last 30 Mins) (Table)": {
                "collection": "vehicle_telemetry_ts",
                "aggregate": [
                    { "$sort": { "ts": 1 } },
                    {
                        "$group": {
                            "_id": "$meta.vehicleID",
                            "lastReported": { "$last": "$ts" }
                        }
                    },
                    {
                        "$match": {
                            "lastReported": { "$lt": dt.datetime.utcnow() - dt.timedelta(minutes=30) }
                        }
                    },
                    { "$sort": { "lastReported": 1 } }
                ],
                "chart": {"type": "table"},
                "tags": ["Maintenance Staff"]
            }
            
        }
    }
}

# The following block of code will create a simple Streamlit dashboard page
st.set_page_config(page_title="Smart Campus Transport Dashboard", layout="wide")
st.title("Smart Campus Transport | Dashboard (Postgres + MongoDB)")

def metric_row(metrics: dict):
    cols = st.columns(len(metrics))
    for (k, v), c in zip(metrics.items(), cols):
        c.metric(k, v)

@st.cache_resource
def get_pg_engine(uri: str):
    return create_engine(uri, pool_pre_ping=True, future=True)

@st.cache_data(ttl=60)
def run_pg_query(_engine, sql: str, params: dict | None = None):
    with _engine.connect() as conn:
        return pd.read_sql(text(sql), conn, params=params or {})

@st.cache_resource
def get_mongo_client(uri: str):
    return MongoClient(uri)

def mongo_overview(client: MongoClient, db_name: str):
    info = client.server_info()
    db = client[db_name]
    colls = db.list_collection_names()
    stats = db.command("dbstats")
    total_docs = sum(db[c].estimated_document_count() for c in colls) if colls else 0
    return {
        "DB": db_name,
        "Collections": f"{len(colls):,}",
        "Total docs (est.)": f"{total_docs:,}",
        "Storage": f"{round(stats.get('storageSize',0)/1024/1024,1)} MB",
        "Version": info.get("version", "unknown")
    }

@st.cache_data(ttl=60)
def run_mongo_aggregate(_client, db_name: str, coll: str, stages: list):
    db = _client[db_name]
    docs = list(db[coll].aggregate(stages, allowDiskUse=True))
    return pd.json_normalize(docs) if docs else pd.DataFrame()

def render_chart(df: pd.DataFrame, spec: dict):
    if df.empty:
        st.info("No rows.")
        return
    ctype = spec.get("type", "table")
    # light datetime parsing for x axes
    for c in df.columns:
        if df[c].dtype == "object":
            try:
                df[c] = pd.to_datetime(df[c])
            except Exception:
                pass

    if ctype == "table":
        st.dataframe(df, use_container_width=True)
    elif ctype == "line":
        st.plotly_chart(px.line(df, x=spec["x"], y=spec["y"]), use_container_width=True)
    elif ctype == "bar":
        st.plotly_chart(px.bar(df, x=spec["x"], y=spec["y"]), use_container_width=True)
    elif ctype == "pie":
        st.plotly_chart(px.pie(df, names=spec["names"], values=spec["values"]), use_container_width=True)
    elif ctype == "heatmap":
        pivot = pd.pivot_table(df, index=spec["rows"], columns=spec["cols"], values=spec["values"], aggfunc="mean")
        st.plotly_chart(px.imshow(pivot, aspect="auto", origin="upper",
                                  labels=dict(x=spec["cols"], y=spec["rows"], color=spec["values"])),
                        use_container_width=True)
    elif ctype == "treemap":
        st.plotly_chart(px.treemap(df, path=spec["path"], values=spec["values"]), use_container_width=True)
    else:
        st.dataframe(df, use_container_width=True)

# The following block of code is for the dashboard sidebar, where you can pick your users, provide parameters, etc.
with st.sidebar:
    st.header("Connections")
    pg_uri = st.text_input("Postgres URI", CONFIG["postgres"]["uri"])     
    mongo_uri = st.text_input("Mongo URI", CONFIG["mongo"]["uri"])        
    mongo_db = st.text_input("Mongo DB name", CONFIG["mongo"]["db_name"]) 
    st.divider()
    auto_run = st.checkbox("Auto-run on selection change", value=False, key="auto_run_global")

    st.header("Role & Parameters")
    role = st.selectbox("User role", ["Student", "Administrator", "Maintenance Staff", "all"], index=3)

    student_id = st.number_input("student_id", min_value=1, value=1, step=1)
    vehicle_id = st.number_input("vehicle_id", min_value=1, value=4, step=1)
    days = st.slider("last N days", 1, 90, 7)

    PARAMS_CTX = {
        "student_id": int(student_id),
        "vehicle_id": int(vehicle_id),
        "days": int(days)
    }

#Postgres part of the dashboard
st.subheader("Postgres")
try:
    
    eng = get_pg_engine(pg_uri)

    with st.expander("Run Postgres query", expanded=True):
        # The following will filter queries by role
        def filter_queries_by_role(qdict: dict, role: str) -> dict:
            def ok(tags):
                t = [s.lower() for s in (tags or ["all"])]
                return "all" in t or role.lower() in t
            return {name: q for name, q in qdict.items() if ok(q.get("tags"))}

        pg_all = CONFIG["postgres"]["queries"]
        pg_q = filter_queries_by_role(pg_all, role)

        names = list(pg_q.keys()) or ["(no queries for this role)"]
        sel = st.selectbox("Choose a saved query", names, key="pg_sel")

        if sel in pg_q:
            q = pg_q[sel]
            sql = qualify(q["sql"])   
            st.code(sql, language="sql")

            run  = auto_run or st.button("▶ Run Postgres", key="pg_run")
            if run:
                wanted = q.get("params", [])
                params = {k: PARAMS_CTX[k] for k in wanted}
                df = run_pg_query(eng, sql, params=params)
                render_chart(df, q["chart"])
        else:
            st.info("No Postgres queries tagged for this role.")
except Exception as e:
    st.error(f"Postgres error: {e}")

# Mongo panel
if CONFIG["mongo"]["enabled"]:
    st.subheader("🍃 MongoDB")
    try:
        mongo_client = get_mongo_client(mongo_uri)   
        metric_row(mongo_overview(mongo_client, mongo_db))

        with st.expander("Run Mongo aggregation", expanded=True):
            mongo_query_names = list(CONFIG["mongo"]["queries"].keys())
            selm = st.selectbox("Choose a saved aggregation", mongo_query_names, key="mongo_sel")
            q = CONFIG["mongo"]["queries"][selm]
            st.write(f"**Collection:** `{q['collection']}`")
            st.code(str(q["aggregate"]), language="python")
            runm = auto_run or st.button("▶ Run Mongo", key="mongo_run")
            if runm:
                dfm = run_mongo_aggregate(mongo_client, mongo_db, q["collection"], q["aggregate"])
                render_chart(dfm, q["chart"])
    except Exception as e:
        st.error(f"Mongo error: {e}")
