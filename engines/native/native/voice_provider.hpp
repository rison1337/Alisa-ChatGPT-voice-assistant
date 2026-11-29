#pragma once
#include <cstdlib>
#include <set>
#include <string>
#include <string_view>

enum class VoiceProvider { ChatGPT, Realtime, Live };

inline VoiceProvider voice_provider() {
    const char *value = std::getenv("ALISA_VOICE_PROVIDER");
    const std::string_view provider = value ? value : "";
    if (provider == "openai-live") return VoiceProvider::Live;
    if (provider == "openai") return VoiceProvider::Realtime;
    return VoiceProvider::ChatGPT;
}

inline bool uses_openai() { return voice_provider() != VoiceProvider::ChatGPT; }

inline const char *default_voice(VoiceProvider provider) {
    if (provider == VoiceProvider::Live) return "brise";
    if (provider == VoiceProvider::Realtime) return "marin";
    return "cove";
}

inline const std::set<std::string> &live_voices() {
    static const std::set<std::string> voices{
        "alloy","ash","ballad","beacon","bossa","brise","calandria","cedar","cinder","compas",
        "coral","delta","destello","echo","flitz","gleam","halo","harema","hornero","juni",
        "luciernaga","marin","meridian","nira","noeul","nuri","pearl","quartz","ripple",
        "sage","shida","shimmer","sillage","stone","tempo","verse","vesper","willow"
    };
    return voices;
}
