#pragma once
#include <chrono>
#include <optional>
#include <filesystem>
#include <fstream>
#include <string>

// Server listening time, not microphone silence. Missing/invalid files disable it.
inline int read_idle_timeout(const std::filesystem::path &path){
    std::ifstream file(path);char buffer[32];
    file.read(buffer,sizeof(buffer));
    if(!file.eof())return 0;
    std::string text(buffer,static_cast<size_t>(file.gcount()));
    auto first=text.find_first_not_of(" \t\r\n"),last=text.find_last_not_of(" \t\r\n");
    if(first==std::string::npos)return 0;
    int value=0;
    for(size_t i=first;i<=last;++i){
        if(text[i]<'0'||text[i]>'9')return 0;
        value=value*10+(text[i]-'0');if(value>3600)return 0;
    }
    return value==0||value>=10?value:0;
}

// Owned by VoiceCall and accessed under its mutex.
class ListeningTimeout {
public:
    using Clock=std::chrono::steady_clock;
    void configure(int seconds){
        if(seconds!=0&&(seconds<10||seconds>3600))seconds=0;
        if(seconds!=timeout){timeout=seconds;since.reset();}
    }
    void state(bool listening){
        if(!listening)since.reset();
        is_listening=listening;
    }
    bool expired(Clock::time_point now,bool output_active){
        if(!timeout||!is_listening||output_active){since.reset();return false;}
        if(!since)since=now;
        return now-*since>=std::chrono::seconds(timeout);
    }
private:
    bool is_listening=false;
    int timeout=0;
    std::optional<Clock::time_point> since;
};
