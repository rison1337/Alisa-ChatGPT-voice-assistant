#pragma once
#include "realtime_search.hpp"
#include <map>

inline std::string live_model() {
    const char *model = getenv("ALISA_OPENAI_MODEL");
    return model && *model ? model : "gpt-live-1.1";
}

inline json create_live_session(const std::string &model, const std::string &voice,
                                const std::string &search_model, const json &history) {
    std::string instructions =
        "Ты голосовой ассистент. Отвечай кратко и естественно на языке собеседника. "
        "Дождись реплики собеседника.\n"
        "Backchannel policy: Use frequent brief, natural acknowledgments while listening. "
        "In Russian, use short sounds like «угу» or «м-м». Do not start the answer mid-sentence.\n"
        "Interruption policy: Stop the main answer when the caller interrupts. "
        "Permit brief listening sounds while they speak.";
    json session = {
        {"model", model}, {"store", false}, {"audio", {{"output", {{"voice", voice}}}}},
        {"input", json::array()}
    };
    if (!search_model.empty()) {
        instructions += model == "gpt-live-1" ?
            "\nDelegation policy: Generate <|SpawnThinking|> for web search and current information." :
            "\nDelegation policy: Delegate to the backend when the caller asks to search the web "
            "or needs current information. The backend can search the web.";
        instructions += " Wait for the backend result. Name a website only if the backend provides its URL. "
                        "For a data feed without a URL, name the kind of feed, such as a weather feed.";
        session["delegation"] = {{"type", "responses"}, {"responses", {
            {"model", search_model}, {"tool_choice", "auto"},
            {"instructions", "Ищи актуальные сведения через web_search. Отвечай коротко, на языке запроса. "
                             "Цитируй источники с доступными ссылками. Если результат пришёл из ленты без URL, "
                             "укажи тип ленты и не приписывай ей сайт."},
            {"tools", json::array({{{"type", "web_search"}, {"search_context_size", "low"}}})}
        }}};
    }
    session["instructions"] = instructions;
    for (const auto &message : history)
        session["input"].push_back(realtime_message(message.at("role"), message.at("text")).at("item"));
    return session;
}

inline std::string exchange_live_sdp(const json &auth, const std::string &sdp,
                                     const json &session, std::atomic<bool> *cancel) {
    std::unique_ptr<CURL, decltype(&curl_easy_cleanup)> curl(curl_easy_init(), curl_easy_cleanup);
    std::unique_ptr<curl_slist, decltype(&curl_slist_free_all)> headers(
        curl_slist_append(nullptr, "Content-Type: application/json"), curl_slist_free_all);
    if (!curl || !headers) throw std::runtime_error("openai_transport_failed");
    const auto body = json{{"session", session}, {"transport", {{"type", "webrtc"}, {"sdp", sdp}}}}.dump();
    const auto token = auth.at("api_key").get<std::string>();
    auto *handle = curl.get();
    curl_easy_setopt(handle, CURLOPT_URL, "https://api.openai.com/v1/live/sessions");
    curl_easy_setopt(handle, CURLOPT_HTTPHEADER, headers.get());
    curl_easy_setopt(handle, CURLOPT_HTTPAUTH, CURLAUTH_BEARER);
    curl_easy_setopt(handle, CURLOPT_XOAUTH2_BEARER, token.c_str());
    curl_easy_setopt(handle, CURLOPT_POSTFIELDS, body.data());
    curl_easy_setopt(handle, CURLOPT_POSTFIELDSIZE_LARGE, static_cast<curl_off_t>(body.size()));
    const auto reply = json::parse(openai_sdp_response(handle, cancel), nullptr, false);
    const auto transport = reply.find("transport");
    if (transport == reply.end() || !transport->is_object())
        throw std::runtime_error("openai_sdp_invalid");
    const auto answer = transport->value("sdp", std::string());
    if (answer.compare(0, 3, "v=0") != 0) throw std::runtime_error("openai_sdp_invalid");
    return answer;
}

inline json live_instruction(const std::string &text) {
    return {{"type", "session.instructions.append"}, {"delegation_id", nullptr}, {"content", text}};
}

class LiveInactivity {
    Clock::time_point last_activity{};
    Clock::time_point last_mic_speech{};
public:
    static constexpr auto timeout = std::chrono::seconds(120);

    void activity(Clock::time_point now) { last_activity=now; }

    bool expired(Clock::time_point now, bool busy, bool mic_speech) {
        if (busy) activity(now);
        if (mic_speech) last_mic_speech=now;
        // Give speech at the deadline time to reach the Live transcript.
        // The local detector alone cannot keep a call open on room noise.
        const bool waiting_for_transcript=last_mic_speech!=Clock::time_point{} &&
            now-last_mic_speech<std::chrono::seconds(3) &&
            now-last_activity<timeout+std::chrono::seconds(8);
        return last_activity!=Clock::time_point{} && now-last_activity>=timeout && !waiting_for_transcript;
    }
};

// Live transcripts have time intervals but no completed-turn event. Keep recent
// fragments per speaker without splitting a user's sentence at a backchannel.
class LiveTranscript {
    static constexpr size_t max_part_bytes=1024;
    struct Part {
        bool assistant;
        int start, end;
        std::string text;
    };
    std::deque<Part> parts;
public:
    void append(bool assistant, const json &event) {
        auto text = event.value("delta", std::string());
        const int start = event.value("start_ms", -1), end = event.value("end_ms", -1);
        if (text.empty() || start<0 || end<start) return;
        if (text.size()>max_part_bytes) {
            size_t tail=text.size()-max_part_bytes;
            while (tail<text.size() && (static_cast<unsigned char>(text[tail])&0xc0)==0x80) ++tail;
            text.erase(0,tail);
        }
        auto previous = std::find_if(parts.rbegin(), parts.rend(),
            [assistant](const Part &part) { return part.assistant == assistant; });
        if (previous != parts.rend() && start>=previous->start && start-previous->end<=600 &&
            previous->text.size()+text.size()<=max_part_bytes) {
            previous->text += text;
            previous->end = std::max(previous->end, end);
        } else {
            parts.push_back({assistant, start, end, text});
            if (parts.size()>24) parts.pop_front();
        }
    }

    json context(json history, bool keep_assistant) const {
        std::vector<Part> ordered(parts.begin(), parts.end());
        std::stable_sort(ordered.begin(), ordered.end(),
            [](const Part &a, const Part &b) { return a.start < b.start; });
        for (const auto &part : ordered)
            if (!part.assistant || keep_assistant)
                history.push_back({{"role", part.assistant ? "assistant" : "user"}, {"text", part.text}});
        while (history.size()>24 || history.dump(2).size()>=8192) history.erase(0);
        return history;
    }
};

// Responses completion snapshots omit the output in Live. Collect the final
// items from the nested events, then use the same validated links as Realtime.
class LiveWebSearch {
    struct Delegation {
        json output=json::array();
        size_t bytes=0;
        Clock::time_point expires=Clock::now()+std::chrono::minutes(2);
    };
    std::map<std::string, Delegation> items;
    json last_result;
    std::string last_error;
    unsigned int completed=0, failed=0, cancelled=0;
public:
    void rejected() { last_error = "responses_validation_failed"; ++failed; }
    void finish() { cancelled+=items.size(); items.clear(); }

    void receive(const json &envelope) {
        const auto id = envelope.value("delegation_id", std::string());
        const auto &event = envelope.at("event");
        const auto type = event.value("type", std::string());
        if (id.empty() || id.size()>128) return;
        const auto now=Clock::now();
        for (auto it=items.begin(); it!=items.end();) {
            if (it->second.expires<=now) it=items.erase(it);
            else ++it;
        }
        auto current = items.find(id);
        if (type=="response.created") {
            if (items.size()<4) items.try_emplace(id);
        } else if (current!=items.end()) {
            if (type=="response.output_item.done" && current->second.output.size()<16) {
                const auto &item=event.at("item");
                const auto kind=item.value("type", std::string());
                if (kind=="message" || kind=="web_search_call") {
                    const auto bytes=item.dump().size();
                    if (bytes<=32*1024-current->second.bytes) {
                        current->second.bytes+=bytes;
                        current->second.output.push_back(item);
                    }
                }
            } else if (type=="response.completed") {
                last_error.clear();
                last_result=nullptr;
                auto output=std::move(current->second.output);
                items.erase(current);
                const bool searched=std::any_of(output.begin(), output.end(), [](const json &item) {
                    return item.value("type","") == std::string("web_search_call") &&
                           item.value("status","") == std::string("completed");
                });
                if (searched) {
                    ++completed;
                    auto result=parse_search_response({{"status","completed"}, {"output",output}});
                    if (result.value("ok",false)) last_result=std::move(result);
                }
            } else if (type=="response.failed" || type=="response.incomplete" || type=="error") {
                last_error="search_failed";
                ++failed;
                items.erase(current);
            } else if (type=="response.cancelled") {
                ++cancelled;
                items.erase(current);
            }
        }
    }

    bool pending(Clock::time_point now) const {
        return std::any_of(items.begin(), items.end(),
            [now](const auto &item) {return item.second.expires>now;});
    }

    json status() const {
        json result={{"pending",pending(Clock::now())},{"completed",completed},{"failed",failed},{"cancelled",cancelled}};
        if (!last_result.is_null()) result["last_result"]=last_result;
        if (!last_error.empty()) result["last_error"]=last_error;
        return result;
    }
};
