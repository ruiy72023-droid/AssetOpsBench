-- 路线A核心SQLite表结构示意；不是上游AssetOpsBench迁移脚本。
-- 审批/方案的完整schema另由任务协议实现；这里保存关联ID及恢复所需操作内容。
-- journal_mode、synchronous、锁及fsync须在实际持久卷验收后设置。
PRAGMA foreign_keys = ON;

CREATE TABLE task_snapshots (
    task_id TEXT PRIMARY KEY,
    state_version INTEGER NOT NULL CHECK (state_version >= 0),
    lifecycle TEXT NOT NULL,
    snapshot_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE operations (
    operation_id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL REFERENCES task_snapshots(task_id),
    proposal_id TEXT NOT NULL,
    proposal_version INTEGER NOT NULL CHECK (proposal_version >= 0),
    logical_step_key TEXT NOT NULL,
    approval_id TEXT,
    payload_hash TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    target_type TEXT NOT NULL,
    target_id TEXT NOT NULL,
    expected_rev TEXT,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'submitted', 'unknown', 'succeeded', 'failed', 'conflict')),
    receipt_json TEXT,
    verification_json TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (task_id, proposal_id, proposal_version, logical_step_key)
);

CREATE TABLE outbox (
    operation_id TEXT PRIMARY KEY REFERENCES operations(operation_id),
    delivery_state TEXT NOT NULL DEFAULT 'pending'
        CHECK (delivery_state IN ('pending', 'dispatching', 'reconcile_required', 'closed')),
    attempt_count INTEGER NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
    next_check_at TEXT,
    last_error_kind TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE task_events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT NOT NULL UNIQUE,
    task_id TEXT NOT NULL REFERENCES task_snapshots(task_id),
    state_version INTEGER NOT NULL CHECK (state_version >= 0),
    event_kind TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE business_views (
    source_db TEXT NOT NULL,
    object_id TEXT NOT NULL,
    observed_rev TEXT,
    verified_at TEXT,
    sync_status TEXT NOT NULL
        CHECK (sync_status IN ('fresh', 'stale', 'reconciling', 'unavailable')),
    snapshot_json TEXT NOT NULL,
    PRIMARY KEY (source_db, object_id)
);

CREATE INDEX operations_unresolved ON operations(status, task_id);
CREATE INDEX outbox_pending ON outbox(delivery_state, next_check_at);
CREATE INDEX task_events_by_task ON task_events(task_id, seq);
