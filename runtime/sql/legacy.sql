CREATE TABLE ixl_scopes (
 scope_id VARCHAR(96) BINARY PRIMARY KEY,scope_key VARCHAR(96) BINARY UNIQUE NOT NULL,tenant_id VARCHAR(96) BINARY,status VARCHAR(16) BINARY NOT NULL DEFAULT 'active'
) ENGINE=InnoDB DEFAULT CHARSET=latin1;
CREATE TABLE ixl_connections (
 scope_id VARCHAR(96) BINARY,connection_id VARCHAR(96) BINARY,connection_key VARCHAR(96) BINARY NOT NULL,channel VARCHAR(16) BINARY NOT NULL DEFAULT 'https',
 destination TEXT,callback TEXT,topic_arn TEXT,queue_url TEXT,inbound_queue_url TEXT,
 sns_dlq TEXT,sqs_dlq TEXT,backpressure TINYINT NOT NULL DEFAULT 0,relay TINYINT NOT NULL DEFAULT 0,status VARCHAR(16) BINARY NOT NULL DEFAULT 'active',
 PRIMARY KEY(scope_id,connection_id),UNIQUE(scope_id,connection_key),FOREIGN KEY(scope_id) REFERENCES ixl_scopes(scope_id)
) ENGINE=InnoDB DEFAULT CHARSET=latin1;
CREATE TABLE ixl_connection_networks (
 scope_id VARCHAR(96) BINARY NOT NULL,connection_id VARCHAR(96) BINARY NOT NULL,network VARCHAR(43) BINARY NOT NULL,
 first_ip TINYBLOB NOT NULL,last_ip TINYBLOB NOT NULL,
 PRIMARY KEY(scope_id,connection_id,network),FOREIGN KEY(scope_id,connection_id) REFERENCES ixl_connections(scope_id,connection_id)
) ENGINE=InnoDB DEFAULT CHARSET=latin1;
CREATE TABLE ixl_ip_limits (
 address TINYBLOB NOT NULL,PRIMARY KEY(address(16)),minute_id BIGINT UNSIGNED NOT NULL,hits INT UNSIGNED NOT NULL,INDEX(minute_id)
) ENGINE=InnoDB DEFAULT CHARSET=latin1;
CREATE TABLE ixl_credentials (
 scope_id VARCHAR(96) BINARY NOT NULL,connection_id VARCHAR(96) BINARY NOT NULL,credential_id VARCHAR(96) BINARY PRIMARY KEY,
 kind VARCHAR(32) BINARY NOT NULL,material TEXT NOT NULL,key_id VARCHAR(96) BINARY NOT NULL,status VARCHAR(16) BINARY NOT NULL DEFAULT 'active',
 valid_from DATETIME,expires_at DATETIME,revoked_at DATETIME,
 INDEX(scope_id,connection_id,status),FOREIGN KEY(scope_id,connection_id) REFERENCES ixl_connections(scope_id,connection_id)
) ENGINE=InnoDB DEFAULT CHARSET=latin1;
CREATE TABLE ixl_rest_mappings (
 scope_id VARCHAR(96) BINARY NOT NULL,connection_id VARCHAR(96) BINARY NOT NULL,object_key VARCHAR(48) BINARY NOT NULL,
 direction VARCHAR(16) BINARY NOT NULL,operation VARCHAR(16) BINARY NOT NULL,method VARCHAR(8) BINARY NOT NULL,path TEXT NOT NULL,
 format VARCHAR(16) BINARY NOT NULL,root VARCHAR(96) BINARY NOT NULL,fields LONGTEXT NOT NULL,
 PRIMARY KEY(scope_id,connection_id,object_key,direction,operation),
 FOREIGN KEY(scope_id,connection_id) REFERENCES ixl_connections(scope_id,connection_id)
) ENGINE=InnoDB DEFAULT CHARSET=latin1;
CREATE TABLE ixl_permissions (
 scope_id VARCHAR(96) BINARY,connection_id VARCHAR(96) BINARY,object_key VARCHAR(48) BINARY,direction VARCHAR(16) BINARY,operation VARCHAR(16) BINARY,
 fields LONGTEXT NOT NULL,record_filter LONGTEXT,masks LONGTEXT,PRIMARY KEY(scope_id,connection_id,object_key,direction,operation),
 FOREIGN KEY(scope_id,connection_id) REFERENCES ixl_connections(scope_id,connection_id)
) ENGINE=InnoDB DEFAULT CHARSET=latin1;
CREATE TABLE ixl_connector_ids (
 scope_id VARCHAR(96) BINARY,connection_id VARCHAR(96) BINARY,object_key VARCHAR(48) BINARY,connector VARCHAR(24) BINARY,endpoint_id CHAR(32),
 external_id VARCHAR(160) BINARY,remote_id VARCHAR(160) BINARY NOT NULL,
 PRIMARY KEY(scope_id,connection_id,object_key,connector,endpoint_id,external_id),
 UNIQUE(scope_id,connection_id,object_key,connector,endpoint_id,remote_id),
 FOREIGN KEY(scope_id,connection_id) REFERENCES ixl_connections(scope_id,connection_id)
) ENGINE=InnoDB DEFAULT CHARSET=latin1;
CREATE TABLE ixl_webhook_nonces (
 scope_id VARCHAR(96) BINARY,connection_id VARCHAR(96) BINARY,signer_id VARCHAR(96) BINARY,nonce VARCHAR(160) BINARY,expires_at DATETIME NOT NULL,
 PRIMARY KEY(scope_id,connection_id,signer_id,nonce),INDEX(expires_at)
) ENGINE=InnoDB DEFAULT CHARSET=latin1;
CREATE TABLE ixl_objects (
 object_key VARCHAR(48) BINARY PRIMARY KEY,label TEXT,draft LONGTEXT,definition LONGTEXT,plan LONGTEXT,status VARCHAR(16) BINARY NOT NULL DEFAULT 'draft',
 updated_at DATETIME
) ENGINE=InnoDB DEFAULT CHARSET=latin1;
CREATE TABLE ixl_dependencies (
 object_key VARCHAR(48) BINARY,path_key VARCHAR(255) BINARY,source_table VARCHAR(64) BINARY NOT NULL,PRIMARY KEY(object_key,path_key),INDEX(source_table,object_key)
) ENGINE=InnoDB DEFAULT CHARSET=latin1;
CREATE TABLE ixl_ddl_steps (
 plan_id VARCHAR(96) BINARY,step_no INT,object_key VARCHAR(48) BINARY,object_name VARCHAR(128) BINARY,previous_ddl LONGTEXT,desired_ddl LONGTEXT,installed_ddl LONGTEXT,
 status VARCHAR(16) BINARY NOT NULL,started_at DATETIME,finished_at DATETIME,error_code VARCHAR(128) BINARY,PRIMARY KEY(plan_id,step_no)
) ENGINE=InnoDB DEFAULT CHARSET=latin1;
CREATE TABLE ixl_write_context (
 connection_id BIGINT UNSIGNED PRIMARY KEY,scope_id VARCHAR(96) BINARY NOT NULL,origin_connection_id VARCHAR(96) BINARY,correlation_id VARCHAR(96) BINARY,root_event_id VARCHAR(96) BINARY
) ENGINE=InnoDB DEFAULT CHARSET=latin1;
CREATE TABLE ixl_identity_map (
 scope_id VARCHAR(96) BINARY,connection_id VARCHAR(96) BINARY,object_key VARCHAR(48) BINARY,external_id VARCHAR(160) BINARY,local_key BLOB NOT NULL,
 logical_identity VARCHAR(128) BINARY NOT NULL,status VARCHAR(16) BINARY NOT NULL DEFAULT 'active',
 PRIMARY KEY(scope_id,connection_id,object_key,external_id),UNIQUE(scope_id,connection_id,object_key,local_key(480))
) ENGINE=InnoDB DEFAULT CHARSET=latin1;
CREATE TABLE ixl_outbox (
 outbox_order BIGINT AUTO_INCREMENT UNIQUE,
 event_id VARCHAR(96) BINARY PRIMARY KEY,root_event_id VARCHAR(96) BINARY NOT NULL,correlation_id VARCHAR(96) BINARY NOT NULL,batch_id VARCHAR(96) BINARY,
 scope_id VARCHAR(96) BINARY NOT NULL,object_key VARCHAR(48) BINARY NOT NULL,origin_connection_id VARCHAR(96) BINARY,destination_id VARCHAR(96) BINARY,
 local_key BLOB NOT NULL,operation VARCHAR(16) BINARY NOT NULL,data LONGTEXT NOT NULL,expected LONGTEXT,cdc_position LONGTEXT,
 created_at DATETIME,planned_at DATETIME,INDEX(planned_at,outbox_order),INDEX(batch_id),INDEX(scope_id,correlation_id)
) ENGINE=InnoDB DEFAULT CHARSET=latin1;
CREATE TABLE ixl_initial_exports (
 scope_id VARCHAR(96) BINARY NOT NULL,connection_id VARCHAR(96) BINARY NOT NULL,object_key VARCHAR(48) BINARY NOT NULL,
 batch_id VARCHAR(96) BINARY NOT NULL UNIQUE,request_id VARCHAR(96) BINARY NOT NULL UNIQUE,created_at DATETIME,
 PRIMARY KEY(scope_id,connection_id,object_key)
) ENGINE=InnoDB DEFAULT CHARSET=latin1;
CREATE TABLE ixl_exports (
 batch_id VARCHAR(96) BINARY PRIMARY KEY,scope_id VARCHAR(96) BINARY NOT NULL,connection_id VARCHAR(96) BINARY NOT NULL,object_key VARCHAR(48) BINARY NOT NULL,
 request_id VARCHAR(96) BINARY NOT NULL UNIQUE,status VARCHAR(16) BINARY NOT NULL DEFAULT 'pending',cursor_data LONGTEXT,filters LONGTEXT,
 captured BIGINT NOT NULL DEFAULT 0,created_at DATETIME,INDEX(scope_id,connection_id,status)
) ENGINE=InnoDB DEFAULT CHARSET=latin1;
CREATE TABLE ixl_export_items (
 batch_id VARCHAR(96) BINARY,object_key VARCHAR(48) BINARY,local_key BLOB,scope_id VARCHAR(96) BINARY NOT NULL,connection_id VARCHAR(96) BINARY NOT NULL,
 data LONGTEXT NOT NULL,created_at DATETIME,PRIMARY KEY(batch_id,object_key,local_key(480))
) ENGINE=InnoDB DEFAULT CHARSET=latin1;
CREATE TABLE ixl_inbox (
 request_id VARCHAR(96) BINARY PRIMARY KEY,scope_id VARCHAR(96) BINARY NOT NULL,connection_id VARCHAR(96) BINARY NOT NULL,idempotency_key VARCHAR(192) BINARY NOT NULL,
 fingerprint LONGTEXT NOT NULL,root_event_id VARCHAR(96) BINARY,correlation_id VARCHAR(96) BINARY NOT NULL,object_key VARCHAR(48) BINARY NOT NULL,
 external_id VARCHAR(160) BINARY,operation VARCHAR(16) BINARY NOT NULL,data LONGTEXT NOT NULL,expected LONGTEXT,result LONGTEXT,status VARCHAR(16) BINARY NOT NULL DEFAULT 'pending',
 lease_id VARCHAR(96) BINARY,lease_until DATETIME,next_attempt_at DATETIME,attempt_no INT NOT NULL DEFAULT 0,
 created_at DATETIME,updated_at DATETIME,
 UNIQUE(scope_id,connection_id,idempotency_key),INDEX(status,next_attempt_at,request_id),INDEX(status,lease_until),INDEX(scope_id,correlation_id)
) ENGINE=InnoDB DEFAULT CHARSET=latin1;
CREATE TABLE ixl_causality (
 scope_id VARCHAR(96) BINARY,root_event_id VARCHAR(96) BINARY,object_key VARCHAR(48) BINARY,logical_identity VARCHAR(128) BINARY,request_id VARCHAR(96) BINARY,
 operation VARCHAR(16) BINARY,effect LONGTEXT,applied_at DATETIME,
 PRIMARY KEY(scope_id,root_event_id,object_key,logical_identity),INDEX(applied_at)
) ENGINE=InnoDB DEFAULT CHARSET=latin1;
CREATE TABLE ixl_deliveries (
 delivery_id VARCHAR(96) BINARY PRIMARY KEY,scope_id VARCHAR(96) BINARY NOT NULL,destination_id VARCHAR(96) BINARY NOT NULL,event_id VARCHAR(96) BINARY,request_id VARCHAR(96) BINARY,
 object_key VARCHAR(48) BINARY NOT NULL,local_key BLOB,cdc_order BIGINT AUTO_INCREMENT UNIQUE,body LONGTEXT NOT NULL,routed_to TEXT NOT NULL,
 status VARCHAR(16) BINARY NOT NULL DEFAULT 'pending',attempt_no INT NOT NULL DEFAULT 0,error_code TEXT,lease_id VARCHAR(96) BINARY,lease_until DATETIME,
 next_attempt_at DATETIME,created_at DATETIME,
 updated_at DATETIME,
 UNIQUE(event_id,destination_id),UNIQUE(request_id,destination_id),
 FOREIGN KEY(scope_id,destination_id) REFERENCES ixl_connections(scope_id,connection_id),
 FOREIGN KEY(event_id) REFERENCES ixl_outbox(event_id),FOREIGN KEY(request_id) REFERENCES ixl_inbox(request_id),
 INDEX(status,next_attempt_at),INDEX(destination_id,scope_id,object_key,local_key(480),cdc_order)
) ENGINE=InnoDB DEFAULT CHARSET=latin1;
CREATE TABLE ixl_delivery_attempts (
 delivery_id VARCHAR(96) BINARY,attempt_no INT,started_at DATETIME,finished_at DATETIME,http_status INT,status VARCHAR(32) BINARY,error_code VARCHAR(128) BINARY,
 PRIMARY KEY(delivery_id,attempt_no)
) ENGINE=InnoDB DEFAULT CHARSET=latin1;
CREATE TABLE ixl_settings (setting_key VARCHAR(64) BINARY PRIMARY KEY,setting_value INT NOT NULL) ENGINE=InnoDB DEFAULT CHARSET=latin1;
CREATE TABLE ixl_source_rows (
 object_key VARCHAR(48) BINARY,scope_id VARCHAR(96) BINARY,local_key BLOB,data LONGTEXT NOT NULL,
 PRIMARY KEY(object_key,scope_id,local_key(480))
) ENGINE=InnoDB DEFAULT CHARSET=latin1;
CREATE TABLE ixl_admins (
  admin_id VARCHAR(96) BINARY PRIMARY KEY,
  login VARCHAR(128) BINARY NOT NULL UNIQUE,
  credential_id BLOB, UNIQUE(credential_id(480)), public_key BLOB, signature_count BIGINT UNSIGNED NOT NULL DEFAULT 0,
  recovery TINYBLOB, invite TINYBLOB, invite_until DATETIME,
  status ENUM('pending','active','disabled') NOT NULL,
  created_at DATETIME
) ENGINE=InnoDB DEFAULT CHARSET=latin1;
CREATE TABLE ixl_admin_roles (
  scope_id VARCHAR(96) BINARY NOT NULL,
  admin_id VARCHAR(96) BINARY NOT NULL,
  role ENUM('Admin','Designer','Operator','Auditor') NOT NULL,
  PRIMARY KEY(scope_id,admin_id,role), FOREIGN KEY(admin_id) REFERENCES ixl_admins(admin_id)
) ENGINE=InnoDB DEFAULT CHARSET=latin1;
CREATE TABLE ixl_sessions (
  verifier TINYBLOB NOT NULL, PRIMARY KEY(verifier(16)),
  admin_id VARCHAR(96) BINARY NOT NULL,
  csrf TEXT NOT NULL, expires_at DATETIME NOT NULL,
  FOREIGN KEY(admin_id) REFERENCES ixl_admins(admin_id), INDEX(admin_id,expires_at)
) ENGINE=InnoDB DEFAULT CHARSET=latin1;
CREATE TABLE ixl_preferences (
  scope_id VARCHAR(96) BINARY NOT NULL,
  admin_id VARCHAR(96) BINARY NOT NULL,
  view_key VARCHAR(64) BINARY NOT NULL,
  settings LONGTEXT NOT NULL, PRIMARY KEY(scope_id,admin_id,view_key),
  FOREIGN KEY(admin_id) REFERENCES ixl_admins(admin_id)
) ENGINE=InnoDB DEFAULT CHARSET=latin1;
CREATE TABLE ixl_audit (
  audit_id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  scope_id VARCHAR(96) BINARY NOT NULL,
  actor VARCHAR(128) BINARY NOT NULL, resource VARCHAR(192) BINARY NOT NULL, operation VARCHAR(64) BINARY NOT NULL, result VARCHAR(64) BINARY NOT NULL,
  correlation_id VARCHAR(96) BINARY NOT NULL, changes LONGTEXT,
  created_at DATETIME,
  INDEX(scope_id,created_at), INDEX(scope_id,correlation_id)
) ENGINE=InnoDB DEFAULT CHARSET=latin1;
CREATE TABLE ixl_cdc_offsets (
 slot SMALLINT PRIMARY KEY, source_uuid CHAR(36) NOT NULL, binlog_file VARCHAR(255) BINARY NOT NULL, binlog_pos BIGINT UNSIGNED NOT NULL,
 blocked TINYINT NOT NULL DEFAULT 0, updated_at DATETIME
) ENGINE=InnoDB DEFAULT CHARSET=latin1;
CREATE TABLE ixl_cdc_history (
 seq BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY, binlog_file VARCHAR(255) BINARY NOT NULL, binlog_pos BIGINT UNSIGNED NOT NULL,
 ddl TEXT NOT NULL, created_at DATETIME, UNIQUE(binlog_file,binlog_pos)
) ENGINE=InnoDB DEFAULT CHARSET=latin1;
CREATE TABLE ixl_business_routes (
 scope_id VARCHAR(96) BINARY NOT NULL,object_key VARCHAR(48) BINARY NOT NULL,operation VARCHAR(16) BINARY NOT NULL,
 mode VARCHAR(16) BINARY NOT NULL,target TEXT,token TEXT,route_id VARCHAR(96) BINARY NOT NULL,
 PRIMARY KEY(scope_id,object_key,operation),UNIQUE(route_id),FOREIGN KEY(scope_id) REFERENCES ixl_scopes(scope_id)
) ENGINE=InnoDB DEFAULT CHARSET=latin1;
CREATE TABLE ixl_business_reviews (
 request_id VARCHAR(96) BINARY PRIMARY KEY,scope_id VARCHAR(96) BINARY NOT NULL,route_id VARCHAR(96) BINARY NOT NULL,
 status VARCHAR(16) BINARY NOT NULL,before_data LONGTEXT,decided_by VARCHAR(96) BINARY,decided_at DATETIME,
 created_at DATETIME,INDEX(scope_id,status,created_at),INDEX(route_id),
 FOREIGN KEY(request_id) REFERENCES ixl_inbox(request_id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=latin1;
CREATE TABLE ixl_reconciliations (
 run_id VARCHAR(96) BINARY PRIMARY KEY,scope_id VARCHAR(96) BINARY NOT NULL,connection_id VARCHAR(96) BINARY NOT NULL,
 object_key VARCHAR(48) BINARY NOT NULL,path TEXT NOT NULL,contract CHAR(32) NOT NULL,
 status VARCHAR(16) BINARY NOT NULL,issue VARCHAR(96) BINARY,cursor_data MEDIUMTEXT,revision BIGINT UNSIGNED NOT NULL DEFAULT 0,
 partner_count BIGINT UNSIGNED NOT NULL DEFAULT 0,local_count BIGINT UNSIGNED NOT NULL DEFAULT 0,
 equal_count BIGINT UNSIGNED NOT NULL DEFAULT 0,changed_count BIGINT UNSIGNED NOT NULL DEFAULT 0,
 created_at DATETIME,
 updated_at DATETIME,
 UNIQUE(scope_id,connection_id,object_key),INDEX(status,updated_at),
 FOREIGN KEY(scope_id,connection_id) REFERENCES ixl_connections(scope_id,connection_id)
) ENGINE=InnoDB DEFAULT CHARSET=latin1;
CREATE TABLE ixl_reconciliation_rows (
 run_id VARCHAR(96) BINARY NOT NULL,external_id VARCHAR(160) BINARY NOT NULL,reason VARCHAR(24) BINARY NOT NULL,
 changed_fields LONGTEXT,payload MEDIUMTEXT,PRIMARY KEY(run_id,external_id),
 FOREIGN KEY(run_id) REFERENCES ixl_reconciliations(run_id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=latin1;
CREATE TABLE ixl_source_cdc (
 slot SMALLINT PRIMARY KEY, configuration_id CHAR(32) NOT NULL, driver VARCHAR(16) BINARY NOT NULL,
 settings LONGTEXT NOT NULL, position_token VARCHAR(96) BINARY NOT NULL, tracked LONGTEXT NOT NULL,
 problem VARCHAR(96) BINARY, updated_at DATETIME
) ENGINE=InnoDB DEFAULT CHARSET=latin1;
CREATE TABLE ixl_receipts (
 request_id VARCHAR(96) BINARY PRIMARY KEY, payload LONGTEXT NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=latin1;
