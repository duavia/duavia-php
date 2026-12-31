#include "recovery.h"
#include <dirent.h>

bool rotate_current(Rotation *r,const char *encoded){
    return !strncmp(encoded,r->id,32)&&encoded[32]=='.';
}

const char *rotate_plain(Rotation *r,const char *encoded){
    return rotate_current(r,encoded)?unseal_with(r->material,r->id,encoded):unseal(encoded);
}

static bool optional(const char *name){
    return eq(name,"enrollment")||eq(name,"install-step")||eq(name,"install-preview")||eq(name,"openai")||
           !strncmp(name,"review-",7)||!strncmp(name,"plan-",5);
}

static int order(const void *a,const void *b){
    return strcmp(str(*(J const *)a),str(*(J const *)b));
}

static J encrypted_files(void){
    J names=A(txt("metadata"),txt("install-source"));
    DIR *dir=opendir(home);
    if(!dir)fail(503,"rotation-directory");
    struct dirent *entry;
    for(;;){
        errno=0;
        entry=readdir(dir);
        if(!entry)break;
        if(optional(entry->d_name))push(names,txt(entry->d_name));
    }
    int error=errno;
    if(closedir(dir)||error)fail(503,"rotation-directory");
    json_object_array_sort(names,order);
    push(names,txt("config"));
    return names;
}

void rotate_files(Rotation *r,bool write){
    J names=encrypted_files();
    each(names,i){
        void *point=mark();
        const char *name=str(at(names,i));
        require(exists(name),"rotation-files");
        const char *encoded=load(name),*plain=rotate_plain(r,encoded);
        if(write){
            if(!rotate_current(r,encoded))save(name,seal_with(r->material,r->id,plain));
            const char *verified=unseal_with(r->material,r->id,load(name));
            require(same(plain,verified),"rotation-files");
        }
        release(point);
    }
    if(write)sync_folder(home);
}
