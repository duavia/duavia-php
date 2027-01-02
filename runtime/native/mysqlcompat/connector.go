package mysqlcompat

import (
	"context"
	"database/sql"
	"database/sql/driver"
	"errors"
	"strings"

	_ "github.com/alexbrainman/odbc"
	"github.com/go-sql-driver/mysql"
)

type odbcConnector struct {
	raw driver.Driver
	dsn string
}

func (o odbcConnector) Connect(context.Context) (driver.Conn, error) {
	return o.raw.Open(o.dsn)
}

func (o odbcConnector) Driver() driver.Driver { return o.raw }

type connector struct {
	raw driver.Connector
	version int
}

func (c connector) Driver() driver.Driver { return c.raw.Driver() }

func (c connector) Connect(ctx context.Context) (driver.Conn,error) {
	raw, err := c.raw.Connect(ctx)
	if err != nil {
		return nil, err
	}
	if _, ok := c.raw.(*odbcConnector); ok && c.version != 0 {
		queries:=[]string{"SET SESSION TRANSACTION ISOLATION LEVEL REPEATABLE READ"}
		if c.version >= 40103 {
			queries=append(queries,"SET time_zone='+00:00'")
		}
		for _,query:=range queries {
			stmt, e := raw.Prepare(query)
			if e == nil {
				_,e = stmt.Exec(nil)
				stmt.Close()
			}
			if e != nil {
				raw.Close()
				return nil,e
			}
		}
	}
	if c.version == 0 || c.version >= 80019 {
		return raw,nil
	}
	return &conn{Conn:raw, version:c.version},nil
}

type conn struct {
	driver.Conn
	version int
}

func (c *conn) Prepare(q string) (driver.Stmt,error) {
	return c.Conn.Prepare(rewrite(q,c.version))
}

func (c *conn) QueryContext(ctx context.Context, q string, args []driver.NamedValue) (driver.Rows,error) {
	if raw,ok := c.Conn.(driver.QueryerContext); ok {
		return raw.QueryContext(ctx,rewrite(q,c.version),args)
	}
	return nil,driver.ErrSkip
}

func (c *conn) ExecContext(ctx context.Context, q string, args []driver.NamedValue) (driver.Result,error) {
	if raw,ok := c.Conn.(driver.ExecerContext); ok {
		return raw.ExecContext(ctx,rewrite(q,c.version),args)
	}
	return nil,driver.ErrSkip
}

func (c *conn) Ping(ctx context.Context) error {
	if raw,ok := c.Conn.(driver.Pinger); ok {
		return raw.Ping(ctx)
	}
	return nil
}

func (c *conn) ResetSession(ctx context.Context) error {
	if raw,ok := c.Conn.(driver.SessionResetter); ok {
		return raw.ResetSession(ctx)
	}
	return nil
}

func (c *conn) IsValid() bool {
	if raw,ok := c.Conn.(driver.Validator); ok {
		return raw.IsValid()
	}
	return true
}

func Charset(version int) string {
	if version > 0 && version < 50503 {
		return "utf8"
	}
	return "utf8mb4"
}

func Open(cfg *mysql.Config, dsn string, version int) (*sql.DB,error) {
	var raw driver.Connector
	if dsn != "" {
		if cfg.Net == "unix" {
			return nil, errors.New("mysql-socket")
		}
		if version>=80000 {return nil,errors.New("source-dsn")}
		escape := func(value string)string{return "{"+strings.ReplaceAll(value,"}","}}")+"}"}
		name := "DSN="+dsn+";UID="+escape(cfg.User)+";PWD="+escape(cfg.Passwd)
		if cfg.DBName!="" {name+=";DATABASE="+escape(cfg.DBName)}
		if version>=40100 {name+=";CHARSET="+Charset(version)}
		pool,err := sql.Open("odbc",name)
		if err != nil {
			return nil,err
		}
		raw = &odbcConnector{pool.Driver(),name}
		pool.Close()
	} else {
		if version==0 {cfg.Collation="latin1_swedish_ci"}
		if version>0 && version<50503 {cfg.Collation="utf8_general_ci"}
		if version != 0 {
			isolation := "transaction_isolation"
			if version < 80000 {
				isolation = "tx_isolation"
			}
			cfg.Params = map[string]string{"time_zone":"'+00:00'",isolation:"'REPEATABLE-READ'"}
		}
		adapter,err := mysql.NewConnector(cfg)
		if err != nil {
			return nil,err
		}
		raw = adapter
	}
	return sql.OpenDB(connector{raw,version}),nil
}
