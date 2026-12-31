CREATE TABLE ixl_business_routes (
 scope_id VARCHAR(96) NOT NULL,object_key VARCHAR(48) NOT NULL,operation VARCHAR(16) NOT NULL,
 mode VARCHAR(16) NOT NULL,target VARCHAR(2048),token TEXT,route_id VARCHAR(96) NOT NULL,
 PRIMARY KEY(scope_id,object_key,operation),UNIQUE(route_id),FOREIGN KEY(scope_id) REFERENCES ixl_scopes(scope_id),
 CHECK(operation IN ('create','update','delete')),CHECK(mode IN ('sql','procedure','rest','plugin','manual'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;
CREATE TABLE ixl_business_reviews (
 request_id VARCHAR(96) PRIMARY KEY,scope_id VARCHAR(96) NOT NULL,route_id VARCHAR(96) NOT NULL,
 status VARCHAR(16) NOT NULL,before_data JSON,decided_by VARCHAR(96),decided_at DATETIME(6),
 created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),INDEX(scope_id,status,created_at),INDEX(route_id),
 FOREIGN KEY(request_id) REFERENCES ixl_inbox(request_id) ON DELETE CASCADE,
 CHECK(status IN ('pending','approved','rejected','dispatch'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;
