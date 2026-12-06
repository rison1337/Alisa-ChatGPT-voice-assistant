#include "settings.hpp"
#include "web_auth.hpp"
#include "http_server.hpp"
#include <cassert>
#include <iostream>

std::string token(double expiry){
    auto text=json{{"exp",expiry}}.dump();
    std::string encoded(4*((text.size()+2)/3),'\0');
    EVP_EncodeBlock(reinterpret_cast<unsigned char *>(encoded.data()),
        reinterpret_cast<const unsigned char *>(text.data()),text.size());
    while(encoded.back()=='=')encoded.pop_back();
    return "e30."+encoded+".signature";
}

int main(int argc,char **argv){
    fs::path dir=argv[1];fs::create_directories(dir);
    if(argc==4){
        ControlServer server(std::stoi(argv[3]),dir,[]{return json{{"ok",true}};},
            [](const json &request){return json{{"action",request.at("action")}};});
        server.run();return 0;
    }
    Settings settings(dir/"settings.json");
    auto a=settings.select("open"),b=settings.select("new");
    assert(a["id"]!=b["id"]);
    settings.update(a["id"],{{"conversation_id","cloud-a"},{"parent_message_id","parent-a"},{"voice_session_id","voice-a"}},"account-a");
    assert(settings.select("previous")["id"]==a["id"]);
    assert(settings.select("previous")["id"]==b["id"]);
    settings.voice("arbor");settings.rename(a["id"],"Тест A");
    Settings reloaded(dir/"settings.json");
    assert(reloaded.view()["voice"]=="fathom");
    auto resumed=reloaded.select("select",a["id"]);
    assert(resumed["parent_message_id"]=="parent-a"&&resumed["voice_session_id"]=="voice-a");
    assert(resumed["account_id"]=="account-a"&&resumed["confirmed"]==true);
    bool rejected=false;try{settings.voice("unknown");}catch(...){rejected=true;}assert(rejected);
    reloaded.add_profile("Саша");
    reloaded.add_profile("Маша");
    rejected=false;try{reloaded.add_profile("саша!");}catch(...){rejected=true;}assert(rejected);
    std::string voice,owner;
    auto family_chat=reloaded.select("open","","10",&voice,&owner);
    assert(owner=="10"&&voice=="cove"&&family_chat["id"]!=a["id"]);
    reloaded.voice("ember");
    auto next_family_chat=reloaded.select("new");
    assert(reloaded.select("previous")["id"]==family_chat["id"]);
    assert(reloaded.select("open","","11")["id"]!=next_family_chat["id"]);
    reloaded.update(family_chat["id"],{{"conversation_id","family-cloud"}},"account-a","10");
    Settings family_reloaded(dir/"settings.json");
    assert(family_reloaded.view()["active_profile"]=="11");
    assert(family_reloaded.select("open","","10",&voice)["conversation_id"]=="family-cloud");
    assert(voice=="ember");
    assert(family_reloaded.select("open","","default")["id"]==a["id"]);
    assert(family_reloaded.view()["voice"]=="fathom");
    family_reloaded.rename_profile("10","Александр");
    assert(family_reloaded.select("open","","10")["id"]==family_chat["id"]);
    assert(family_reloaded.view()["voice"]=="ember");
    family_reloaded.remove_profile("10");
    assert(family_reloaded.view()["active_profile"]=="default");
    assert(family_reloaded.view()["chats"].size()==2);
    assert(read_json(dir/"family-history/10.json")["chats"][0]["id"]==family_chat["id"]);
    std::ifstream greetings(dir/"family-greetings.txt");
    std::string greeting;
    assert(std::getline(greetings,greeting)&&greeting=="11\tпривет это маша");
    assert(!std::getline(greetings,greeting));
    family_reloaded.add_profile("Саша");
    Settings edited(dir/"settings.json");
    assert(edited.view()["family"].size()==3);
    assert(edited.select("open","","12")["id"]!=family_chat["id"]);
    auto now=std::chrono::duration<double>(std::chrono::system_clock::now().time_since_epoch()).count();
    assert(web_auth_current({{"access_token",token(now+3600)}}));
    assert(!web_auth_current({{"access_token",token(now+60)}}));
    assert(!web_auth_current({{"access_token","malformed"}}));
    assert(!web_auth_current({{"access_token","a.====.b"}}));
    std::cout<<"settings persistence, separate chats, voice aliases, auth expiry: passed\n";
}
