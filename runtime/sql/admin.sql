CREATE TABLE ixl_admins (
  admin_id VARCHAR(96) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
  login VARCHAR(128) COLLATE utf8mb4_bin NOT NULL UNIQUE,
  credential_id VARBINARY(1024) UNIQUE, public_key BLOB, signature_count BIGINT UNSIGNED NOT NULL DEFAULT 0,
  recovery BINARY(16), invite BINARY(16), invite_until DATETIME(6),
  status ENUM('pending','active','disabled') NOT NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE TABLE ixl_admin_roles (
  scope_id VARCHAR(96) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  admin_id VARCHAR(96) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  role ENUM('Admin','Designer','Operator','Auditor') NOT NULL,
  PRIMARY KEY(scope_id,admin_id,role), FOREIGN KEY(admin_id) REFERENCES ixl_admins(admin_id)
) ENGINE=InnoDB;
CREATE TABLE ixl_sessions (
  verifier BINARY(16) PRIMARY KEY,
  admin_id VARCHAR(96) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  csrf TEXT NOT NULL, expires_at DATETIME(6) NOT NULL,
  FOREIGN KEY(admin_id) REFERENCES ixl_admins(admin_id), INDEX(admin_id,expires_at)
) ENGINE=InnoDB;
CREATE TABLE ixl_preferences (
  scope_id VARCHAR(96) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  admin_id VARCHAR(96) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  view_key VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  settings JSON NOT NULL, PRIMARY KEY(scope_id,admin_id,view_key),
  FOREIGN KEY(admin_id) REFERENCES ixl_admins(admin_id)
) ENGINE=InnoDB;
CREATE TABLE ixl_audit (
  audit_id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  scope_id VARCHAR(96) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  actor VARCHAR(128) NOT NULL, resource VARCHAR(192) NOT NULL, operation VARCHAR(64) NOT NULL, result VARCHAR(64) NOT NULL,
  correlation_id VARCHAR(96) CHARACTER SET ascii COLLATE ascii_bin NOT NULL, changes JSON,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  INDEX(scope_id,created_at), INDEX(scope_id,correlation_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
