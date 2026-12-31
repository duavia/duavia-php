CREATE TABLE ixl_reconciliations (
 run_id VARCHAR(96) PRIMARY KEY,scope_id VARCHAR(96) NOT NULL,connection_id VARCHAR(96) NOT NULL,
 object_key VARCHAR(48) NOT NULL,path VARCHAR(1024) NOT NULL,contract CHAR(32) NOT NULL,
 status VARCHAR(16) NOT NULL,issue VARCHAR(96),cursor_data MEDIUMTEXT,revision BIGINT UNSIGNED NOT NULL DEFAULT 0,
 partner_count BIGINT UNSIGNED NOT NULL DEFAULT 0,local_count BIGINT UNSIGNED NOT NULL DEFAULT 0,
 equal_count BIGINT UNSIGNED NOT NULL DEFAULT 0,changed_count BIGINT UNSIGNED NOT NULL DEFAULT 0,
 created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
 updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
 UNIQUE(scope_id,connection_id,object_key),INDEX(status,updated_at),
 FOREIGN KEY(scope_id,connection_id) REFERENCES ixl_connections(scope_id,connection_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;
CREATE TABLE ixl_reconciliation_rows (
 run_id VARCHAR(96) NOT NULL,external_id VARCHAR(160) NOT NULL,reason VARCHAR(24) NOT NULL,
 changed_fields JSON,payload MEDIUMTEXT,PRIMARY KEY(run_id,external_id),
 FOREIGN KEY(run_id) REFERENCES ixl_reconciliations(run_id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;
