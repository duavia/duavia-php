#include "recovery.h"

static void owned(Rotation *r){
    require(exists("paused"),"pause-required");
    J row=r->db->version<40100?one(r->db,"SELECT CONNECTION_ID()=? AS owned",r->session):
        one(r->db,"SELECT IS_USED_LOCK(?)=CONNECTION_ID() AS owned",txt(r->lock));
    if(!yes(get(row,"owned")))fail(409,"not-exclusive");
}

void rotate_begin(Rotation *r){
    begin(r->db);
    owned(r);
}

void rotate_commit(Rotation *r){
    owned(r);
    commit(r->db);
}

static void acquire(Rotation *r){
    J cfg=decode(rotate_plain(r,load("config")));
    J source=decode(rotate_plain(r,load("install-source")));
    require(cfg&&source&&*val(cfg,"database")&&*val(source,"uuid"),"invalid-config");
    r->db=connect_db(cfg,get(cfg,"runtime"));
    r->lock=fmt("duavia.%s",val(cfg,"database"));
    J state=one(r->db,mysql_legacy(r->db)?"SELECT GET_LOCK(?,0) AS held,CONNECTION_ID() AS session_no,DATABASE() AS db_name":
        "SELECT GET_LOCK(?,0) AS held,@@server_uuid AS server_id,DATABASE() AS db_name",txt(r->lock));
    r->session=get(state,"session_no");
    if(mysql_legacy(r->db))put(state,"server_id",txt(mysql_identity(cfg)));
    if(!yes(get(state,"held")))fail(409,"not-exclusive");
    require(eq(val(state,"server_id"),val(source,"uuid"))&&eq(val(state,"db_name"),val(source,"database")),"source-changed");
}

static void confirm(Rotation *r){
    char ack;
    if(printf("%s\n",r->id)<0||fflush(stdout))fail(409,"rotation-confirmation");
    exact_read(STDIN_FILENO,&ack,1);
    require(ack=='1',"rotation-confirmation");
    rotate_begin(r);
    if(!one(r->db,"SELECT 1 FROM ixl_audit WHERE scope_id='default' AND operation='rotate-key' AND correlation_id=? LIMIT 1",txt(r->id))){
        execute(r->db,"INSERT INTO ixl_audit(scope_id,actor,operation,resource,result,correlation_id) "
            "VALUES('default','cli','rotate-key','master','ok',?)",txt(r->id));
    }
    rotate_commit(r);
}

void rotate_database(void){
    require(exists("paused"),"pause-required");
    initialize_key(master);
    Rotation session={0};
    exact_read(STDIN_FILENO,session.material,sizeof session.material);
    session.id=md5hex(session.material,sizeof session.material);
    acquire(&session);
    rotate_files(&session,false);
    rotate_credentials(&session,false);
    rotate_begin(&session);
    execute(session.db,"DELETE FROM ixl_sessions");
    rotate_commit(&session);
    rotate_credentials(&session,true);
    rotate_begin(&session);
    rotate_files(&session,true);
    rotate_commit(&session);
    confirm(&session);
    one(session.db,"SELECT RELEASE_LOCK(?) AS released",txt(session.lock));
    OPENSSL_cleanse(session.material,sizeof session.material);
}
