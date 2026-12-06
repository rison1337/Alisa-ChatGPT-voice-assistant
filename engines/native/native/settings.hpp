#pragma once
#include "common.hpp"
#include "../station/command_text.h"
#include <algorithm>
#include <set>

class Settings {
    fs::path file;mutable std::mutex mutex;json doc;
    void save(){write_json(file,doc);}
    json &profile(const std::string &id){
        if(id=="default")return doc;
        if(!doc["profiles"].contains(id))throw std::runtime_error("profile_not_found");
        return doc["profiles"][id];
    }
    std::string active()const{return doc.value("active_profile",std::string("default"));}
    void write_greetings(){
        const auto path=file.parent_path()/"family-greetings.txt";
        const auto temporary=path.string()+".new";
        std::ofstream out(temporary);
        for(auto it=doc["profiles"].begin();it!=doc["profiles"].end();++it)
            out<<it.key()<<'\t'<<it.value().at("greeting").get<std::string>()<<'\n';
        out.close();
        if(!out||::rename(temporary.c_str(),path.c_str())!=0)throw std::runtime_error("greetings_write_failed");
    }
    json &find(json &owner,const std::string &id){
        for(auto &chat:owner["chats"])if(chat.value("id",std::string())==id)return chat;
        throw std::runtime_error("chat_not_found");
    }
    static std::string profile_greeting(const std::string &name){
        if(name.empty()||name.size()>80||name.find_first_of("\r\n\t")!=std::string::npos)
            throw std::runtime_error("invalid_profile_name");
        unsigned char normalized[1025];
        if(!normalize_command(reinterpret_cast<const unsigned char *>(name.data()),name.size(),normalized))
            throw std::runtime_error("invalid_profile_name");
        return "привет это "+std::string(reinterpret_cast<const char *>(normalized));
    }
    void require_unique_greeting(const std::string &greeting,const std::string &except={}){
        for(auto it=doc["profiles"].begin();it!=doc["profiles"].end();++it)
            if(it.key()!=except&&it.value()["greeting"]==greeting)throw std::runtime_error("duplicate_greeting");
    }
    void save_profiles(json previous){
        try{write_greetings();save();}
        catch(...){
            doc=std::move(previous);
            try{write_greetings();}catch(...){}
            throw;
        }
    }
public:
    explicit Settings(fs::path path):file(std::move(path)){
        if(fs::exists(file))doc=read_json(file);
        else {doc={{"version",1},{"voice","cove"},{"selected",""},{"previous",""},{"chats",json::array()}};save();}
        if(doc.value("version",0)!=1||!doc["chats"].is_array()||doc["chats"].size()>64)throw std::runtime_error("invalid_settings");
        if(!doc.contains("profiles"))doc["profiles"]=json::object();
        if(!doc["profiles"].is_object()||doc["profiles"].size()>8)throw std::runtime_error("invalid_settings");
        profile(active());
        write_greetings();
    }
    json view(){
        std::lock_guard<std::mutex> lock(mutex);
        auto result=profile(active());
        result.erase("profiles");
        result.erase("active_profile");
        result.erase("next_profile_id");
        result["active_profile"]=active();
        result["family"]=json::array({{{"id","default"},{"name","По умолчанию"}}});
        for(auto it=doc["profiles"].begin();it!=doc["profiles"].end();++it)
            result["family"].push_back({{"id",it.key()},{"name",it.value().at("name")},{"greeting",it.value().at("greeting")}});
        return result;
    }
    void add_profile(const std::string &name){
        auto greeting=profile_greeting(name);
        std::lock_guard<std::mutex> lock(mutex);
        auto &profiles=doc["profiles"];
        require_unique_greeting(greeting);
        if(profiles.size()>=8)throw std::runtime_error("profile_limit");
        int next=doc.value("next_profile_id",10);
        for(auto it=profiles.begin();it!=profiles.end();++it)next=std::max(next,std::stoi(it.key())+1);
        if(next>999999999)throw std::runtime_error("profile_limit");
        auto previous=doc;
        profiles[std::to_string(next)]={{"name",name},{"greeting",greeting},{"voice","cove"},{"selected",""},{"previous",""},{"chats",json::array()}};
        doc["next_profile_id"]=next+1;
        save_profiles(std::move(previous));
    }
    void rename_profile(const std::string &id,const std::string &name){
        auto greeting=profile_greeting(name);
        std::lock_guard<std::mutex> lock(mutex);
        if(id=="default")throw std::runtime_error("default_profile");
        auto &entry=profile(id);
        require_unique_greeting(greeting,id);
        auto previous=doc;
        entry["name"]=name;
        entry["greeting"]=greeting;
        save_profiles(std::move(previous));
    }
    void remove_profile(const std::string &id){
        std::lock_guard<std::mutex> lock(mutex);
        if(id=="default")throw std::runtime_error("default_profile");
        auto &entry=profile(id);
        write_json(file.parent_path()/"family-history"/(id+".json"),entry);
        auto previous=doc;
        doc["profiles"].erase(id);
        doc["next_profile_id"]=std::max(doc.value("next_profile_id",10),std::stoi(id)+1);
        if(active()==id)doc["active_profile"]="default";
        save_profiles(std::move(previous));
    }
    void require_profile(const std::string &id){
        std::lock_guard<std::mutex> lock(mutex);
        profile(id);
    }
    void voice(std::string value){
        static const std::set<std::string> allowed={"breeze","cove","ember","fathom","glimmer","juniper","maple","orbit","vale"};
        if(value=="arbor")value="fathom";if(value=="sol")value="glimmer";if(value=="spruce")value="orbit";
        if(!allowed.count(value))throw std::runtime_error("invalid_voice");
        std::lock_guard<std::mutex> lock(mutex);profile(active())["voice"]=value;save();
    }
    json select(const std::string &action,const std::string &id={},const std::string &profile_id={},std::string *call_voice=nullptr,std::string *call_profile=nullptr){
        std::lock_guard<std::mutex> lock(mutex);
        const std::string owner_id=profile_id.empty()?active():profile_id;
        auto &owner=profile(owner_id);
        if(call_voice)*call_voice=owner.value("voice",std::string("cove"));
        if(call_profile)*call_profile=owner_id;
        std::string selected=owner.value("selected",std::string()),target=selected;
        if(action=="new"||(selected.empty()&&action=="open")){
            if(owner["chats"].size()>=64)throw std::runtime_error("chat_limit");
            target=random_id();
            owner["chats"].push_back({{"id",target},{"title","Чат "+std::to_string(owner["chats"].size()+1)},
                {"conversation_id",""},{"parent_message_id",""},{"account_id",""},{"confirmed",false}});
        }else if(action=="previous"){
            target=owner.value("previous",std::string());if(target.empty())throw std::runtime_error("no_previous_chat");
        }else if(action=="select")target=id;
        auto entry=find(owner,target);
        if(target!=selected){
            owner["previous"]=selected;
            owner["selected"]=target;
        }
        if(owner_id!=active()||target!=selected){
            doc["active_profile"]=owner_id;
            save();
        }
        return entry;
    }
    void update(const std::string &id,const json &values,const std::string &account,const std::string &profile_id={}){
        std::lock_guard<std::mutex> lock(mutex);auto &entry=find(profile(profile_id.empty()?active():profile_id),id);bool modified=false;
        for(const char *key:{"conversation_id","parent_message_id","voice_session_id"}){
            if(values.contains(key)&&values[key].is_string()&&values[key].get<std::string>().size()<128&&entry[key]!=values[key]){
                entry[key]=values[key];modified=true;
            }
        }
        if(!entry.value("conversation_id",std::string()).empty()){
            entry["confirmed"]=true;entry["account_id"]=account;
        }
        if(modified)save();
    }
    void rename(const std::string &id,const std::string &name){
        if(name.empty()||name.size()>120||name.find_first_of("\r\n\t")!=std::string::npos)throw std::runtime_error("invalid_title");
        std::lock_guard<std::mutex> lock(mutex);find(profile(active()),id)["title"]=name;save();
    }
};
