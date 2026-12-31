CREATE TABLE ixl_scopes (
 scope_id VARCHAR(96) PRIMARY KEY,scope_key VARCHAR(96) UNIQUE NOT NULL,tenant_id VARCHAR(96),status VARCHAR(16) NOT NULL DEFAULT 'active'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;
CREATE TABLE ixl_connections (
 scope_id VARCHAR(96),connection_id VARCHAR(96),connection_key VARCHAR(96) NOT NULL,channel VARCHAR(16) NOT NULL DEFAULT 'https',
 destination VARCHAR(2048),callback VARCHAR(2048),topic_arn VARCHAR(512),queue_url VARCHAR(1024),inbound_queue_url VARCHAR(1024),
 sns_dlq VARCHAR(1024),sqs_dlq VARCHAR(1024),backpressure BOOLEAN NOT NULL DEFAULT FALSE,relay BOOLEAN NOT NULL DEFAULT FALSE,status VARCHAR(16) NOT NULL DEFAULT 'active',
 PRIMARY KEY(scope_id,connection_id),UNIQUE(scope_id,connection_key),FOREIGN KEY(scope_id) REFERENCES ixl_scopes(scope_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;
CREATE TABLE ixl_connection_networks (
 scope_id VARCHAR(96) NOT NULL,connection_id VARCHAR(96) NOT NULL,network VARCHAR(43) NOT NULL,
 first_ip VARBINARY(16) NOT NULL,last_ip VARBINARY(16) NOT NULL,
 PRIMARY KEY(scope_id,connection_id,network),FOREIGN KEY(scope_id,connection_id) REFERENCES ixl_connections(scope_id,connection_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;
CREATE TABLE ixl_ip_limits (
 address VARBINARY(16) PRIMARY KEY,minute_id BIGINT UNSIGNED NOT NULL,hits INT UNSIGNED NOT NULL,INDEX(minute_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;
CREATE TABLE ixl_credentials (
 scope_id VARCHAR(96) NOT NULL,connection_id VARCHAR(96) NOT NULL,credential_id VARCHAR(96) PRIMARY KEY,
 kind VARCHAR(32) NOT NULL,material TEXT NOT NULL,key_id VARCHAR(96) NOT NULL,status VARCHAR(16) NOT NULL DEFAULT 'active',
 valid_from DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),expires_at DATETIME(6),revoked_at DATETIME(6),
 INDEX(scope_id,connection_id,status),FOREIGN KEY(scope_id,connection_id) REFERENCES ixl_connections(scope_id,connection_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;
CREATE TABLE ixl_rest_mappings (
 scope_id VARCHAR(96) NOT NULL,connection_id VARCHAR(96) NOT NULL,object_key VARCHAR(48) NOT NULL,
 direction VARCHAR(16) NOT NULL,operation VARCHAR(16) NOT NULL,method VARCHAR(8) NOT NULL,path VARCHAR(2048) NOT NULL,
 format VARCHAR(16) NOT NULL,root VARCHAR(96) NOT NULL,fields JSON NOT NULL,
 PRIMARY KEY(scope_id,connection_id,object_key,direction,operation),
 FOREIGN KEY(scope_id,connection_id) REFERENCES ixl_connections(scope_id,connection_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;
CREATE TABLE ixl_permissions (
 scope_id VARCHAR(96),connection_id VARCHAR(96),object_key VARCHAR(48),direction VARCHAR(16),operation VARCHAR(16),
 fields JSON NOT NULL,record_filter JSON,masks JSON,PRIMARY KEY(scope_id,connection_id,object_key,direction,operation),
 FOREIGN KEY(scope_id,connection_id) REFERENCES ixl_connections(scope_id,connection_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;
CREATE TABLE ixl_connector_ids (
 scope_id VARCHAR(96),connection_id VARCHAR(96),object_key VARCHAR(48),connector VARCHAR(24),endpoint_id CHAR(32),
 external_id VARCHAR(160),remote_id VARCHAR(160) NOT NULL,
 PRIMARY KEY(scope_id,connection_id,object_key,connector,endpoint_id,external_id),
 UNIQUE(scope_id,connection_id,object_key,connector,endpoint_id,remote_id),
 FOREIGN KEY(scope_id,connection_id) REFERENCES ixl_connections(scope_id,connection_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;
CREATE TABLE ixl_webhook_nonces (
 scope_id VARCHAR(96),connection_id VARCHAR(96),signer_id VARCHAR(96),nonce VARCHAR(160),expires_at DATETIME(6) NOT NULL,
 PRIMARY KEY(scope_id,connection_id,signer_id,nonce),INDEX(expires_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;
CREATE TABLE ixl_objects (
 object_key VARCHAR(48) PRIMARY KEY,label VARCHAR(160),draft JSON,definition JSON,plan JSON,status VARCHAR(16) NOT NULL DEFAULT 'draft',
 updated_at DATETIME(6) DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;
CREATE TABLE ixl_dependencies (
 object_key VARCHAR(48),path_key VARCHAR(256),source_table VARCHAR(64) NOT NULL,PRIMARY KEY(object_key,path_key),INDEX(source_table,object_key)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;
CREATE TABLE ixl_ddl_steps (
 plan_id VARCHAR(96),step_no INT,object_key VARCHAR(48),object_name VARCHAR(128),previous_ddl LONGTEXT,desired_ddl LONGTEXT,installed_ddl LONGTEXT,
 status VARCHAR(16) NOT NULL,started_at DATETIME(6),finished_at DATETIME(6),error_code VARCHAR(128),PRIMARY KEY(plan_id,step_no)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;
CREATE TABLE ixl_write_context (
 connection_id BIGINT UNSIGNED PRIMARY KEY,scope_id VARCHAR(96) NOT NULL,origin_connection_id VARCHAR(96),correlation_id VARCHAR(96),root_event_id VARCHAR(96)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;
CREATE TABLE ixl_identity_map (
 scope_id VARCHAR(96),connection_id VARCHAR(96),object_key VARCHAR(48),external_id VARCHAR(160),local_key VARBINARY(1024) NOT NULL,
 logical_identity VARCHAR(128) NOT NULL,status VARCHAR(16) NOT NULL DEFAULT 'active',
 PRIMARY KEY(scope_id,connection_id,object_key,external_id),UNIQUE(scope_id,connection_id,object_key,local_key)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;
CREATE TABLE ixl_outbox (
 event_id VARCHAR(96) PRIMARY KEY,root_event_id VARCHAR(96) NOT NULL,correlation_id VARCHAR(96) NOT NULL,batch_id VARCHAR(96),
 scope_id VARCHAR(96) NOT NULL,object_key VARCHAR(48) NOT NULL,origin_connection_id VARCHAR(96),destination_id VARCHAR(96),
 local_key VARBINARY(1024) NOT NULL,operation VARCHAR(16) NOT NULL,data JSON NOT NULL,expected JSON,cdc_position JSON,
 created_at DATETIME(6) DEFAULT CURRENT_TIMESTAMP(6),planned_at DATETIME(6),INDEX(planned_at,created_at),INDEX(batch_id),INDEX(scope_id,correlation_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;
CREATE TABLE ixl_initial_exports (
 scope_id VARCHAR(96) NOT NULL,connection_id VARCHAR(96) NOT NULL,object_key VARCHAR(48) NOT NULL,
 batch_id VARCHAR(96) NOT NULL UNIQUE,request_id VARCHAR(96) NOT NULL UNIQUE,created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
 PRIMARY KEY(scope_id,connection_id,object_key)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;
CREATE TABLE ixl_exports (
 batch_id VARCHAR(96) PRIMARY KEY,scope_id VARCHAR(96) NOT NULL,connection_id VARCHAR(96) NOT NULL,object_key VARCHAR(48) NOT NULL,
 request_id VARCHAR(96) NOT NULL UNIQUE,status VARCHAR(16) NOT NULL DEFAULT 'pending',cursor_data JSON,filters JSON,
 captured BIGINT NOT NULL DEFAULT 0,created_at DATETIME(6) DEFAULT CURRENT_TIMESTAMP(6),INDEX(scope_id,connection_id,status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;
CREATE TABLE ixl_export_items (
 batch_id VARCHAR(96),object_key VARCHAR(48),local_key VARBINARY(1024),scope_id VARCHAR(96) NOT NULL,connection_id VARCHAR(96) NOT NULL,
 data JSON NOT NULL,created_at DATETIME(6) DEFAULT CURRENT_TIMESTAMP(6),PRIMARY KEY(batch_id,object_key,local_key)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;
CREATE TABLE ixl_inbox (
 request_id VARCHAR(96) PRIMARY KEY,scope_id VARCHAR(96) NOT NULL,connection_id VARCHAR(96) NOT NULL,idempotency_key VARCHAR(192) NOT NULL,
 fingerprint LONGTEXT NOT NULL,root_event_id VARCHAR(96),correlation_id VARCHAR(96) NOT NULL,object_key VARCHAR(48) NOT NULL,
 external_id VARCHAR(160),operation VARCHAR(16) NOT NULL,data JSON NOT NULL,expected JSON,result JSON,status VARCHAR(16) NOT NULL DEFAULT 'pending',
 lease_id VARCHAR(96),lease_until DATETIME(6),next_attempt_at DATETIME(6) DEFAULT CURRENT_TIMESTAMP(6),attempt_no INT NOT NULL DEFAULT 0,
 created_at DATETIME(6) DEFAULT CURRENT_TIMESTAMP(6),updated_at DATETIME(6) DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
 UNIQUE(scope_id,connection_id,idempotency_key),INDEX(status,next_attempt_at,request_id),INDEX(status,lease_until),INDEX(scope_id,correlation_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;
CREATE TABLE ixl_causality (
 scope_id VARCHAR(96),root_event_id VARCHAR(96),object_key VARCHAR(48),logical_identity VARCHAR(128),request_id VARCHAR(96),
 operation VARCHAR(16),effect JSON,applied_at DATETIME(6) DEFAULT CURRENT_TIMESTAMP(6),
 PRIMARY KEY(scope_id,root_event_id,object_key,logical_identity),INDEX(applied_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;
CREATE TABLE ixl_deliveries (
 delivery_id VARCHAR(96) PRIMARY KEY,scope_id VARCHAR(96) NOT NULL,destination_id VARCHAR(96) NOT NULL,event_id VARCHAR(96),request_id VARCHAR(96),
 object_key VARCHAR(48) NOT NULL,local_key VARBINARY(1024),cdc_order BIGINT AUTO_INCREMENT UNIQUE,body JSON NOT NULL,routed_to VARCHAR(2048) NOT NULL,
 status VARCHAR(16) NOT NULL DEFAULT 'pending',attempt_no INT NOT NULL DEFAULT 0,error_code VARCHAR(256),lease_id VARCHAR(96),lease_until DATETIME(6),
 next_attempt_at DATETIME(6) DEFAULT CURRENT_TIMESTAMP(6),created_at DATETIME(6) DEFAULT CURRENT_TIMESTAMP(6),
 updated_at DATETIME(6) DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
 CHECK((event_id IS NULL) <> (request_id IS NULL)),UNIQUE(event_id,destination_id),UNIQUE(request_id,destination_id),
 FOREIGN KEY(scope_id,destination_id) REFERENCES ixl_connections(scope_id,connection_id),
 FOREIGN KEY(event_id) REFERENCES ixl_outbox(event_id),FOREIGN KEY(request_id) REFERENCES ixl_inbox(request_id),
 INDEX(status,next_attempt_at),INDEX(destination_id,scope_id,object_key,local_key,cdc_order)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;
CREATE TABLE ixl_delivery_attempts (
 delivery_id VARCHAR(96),attempt_no INT,started_at DATETIME(6),finished_at DATETIME(6),http_status INT,status VARCHAR(32),error_code VARCHAR(128),
 PRIMARY KEY(delivery_id,attempt_no)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;
CREATE TABLE ixl_settings (setting_key VARCHAR(64) PRIMARY KEY,setting_value INT NOT NULL) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;
CREATE TABLE ixl_source_rows (
 object_key VARCHAR(48),scope_id VARCHAR(96),local_key VARBINARY(1024),data JSON NOT NULL,
 PRIMARY KEY(object_key,scope_id,local_key)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;
CREATE TRIGGER ixl_event_context BEFORE INSERT ON ixl_outbox FOR EACH ROW
 SET NEW.root_event_id=IF(NEW.root_event_id='',NEW.event_id,NEW.root_event_id),
     NEW.correlation_id=IF(NEW.correlation_id='',NEW.event_id,NEW.correlation_id);
CREATE TRIGGER ixl_event_causality AFTER INSERT ON ixl_outbox FOR EACH ROW
 INSERT INTO ixl_causality(scope_id,root_event_id,object_key,logical_identity,operation,effect)
 SELECT NEW.scope_id,NEW.root_event_id,NEW.object_key,MD5(NEW.local_key),NEW.operation,NEW.data
 FROM DUAL WHERE NEW.operation<>'export'
 ON DUPLICATE KEY UPDATE effect=NEW.data;
CREATE TRIGGER ixl_event_identity AFTER INSERT ON ixl_outbox FOR EACH ROW
 UPDATE ixl_identity_map SET status='deleted' WHERE NEW.operation='delete' AND scope_id=NEW.scope_id
 AND object_key=NEW.object_key AND local_key=NEW.local_key;
CREATE TRIGGER ixl_capture_export AFTER INSERT ON ixl_export_items FOR EACH ROW
 INSERT INTO ixl_outbox(event_id,root_event_id,correlation_id,batch_id,scope_id,object_key,destination_id,local_key,operation,data)
 VALUES(UUID(),NEW.batch_id,NEW.batch_id,NEW.batch_id,NEW.scope_id,NEW.object_key,NEW.connection_id,NEW.local_key,'export',NEW.data);
