#include "realtime.hpp"
#include "settings.hpp"
#include <cassert>

int main() {
    const auto session = create_realtime_session("gpt-realtime-2.1-mini", "marin", true);
    assert(session["type"] == "realtime");
    assert(session["audio"]["input"]["turn_detection"]["interrupt_response"] == true);
    assert(session["audio"]["input"]["transcription"]["model"] == "gpt-4o-mini-transcribe");
    assert(session["audio"]["output"]["voice"] == "marin");
    assert(!create_realtime_session("gpt-realtime-2.1", "cedar", false)["audio"]["input"].contains("transcription"));
    assert(realtime_message("user", "Question")["item"]["content"][0]["type"] == "input_text");
    assert(realtime_message("assistant", "Answer")["item"]["content"][0]["type"] == "output_text");

    RealtimeHistory history;
    history.remember("question", "user");
    history.remember("interrupted", "assistant", "response-1");
    history.transcript("interrupted", "An interrupted response");
    history.cleared("response-1");
    history.remember("answer", "assistant", "response-2");
    history.transcript("answer", "A complete response");
    // Input transcription can arrive after the assistant started responding.
    history.transcript("question", "Initial question");
    assert(history.view().size() == 1);
    history.stopped("response-2");
    auto saved = history.view();
    assert(saved.size() == 2);
    assert(saved[0]["text"] == "Initial question");
    assert(saved[1]["text"] == "A complete response");
    RealtimeHistory reopened;
    reopened.restore(saved);
    reopened.restore(json::array({nullptr, {{"role", 123}, {"text", "invalid"}}}));
    assert(reopened.view() == saved);
    assert(valid_realtime_key("sk-test-placeholder"));
    assert(!valid_realtime_key("sk-test-placeholder\nCookie: value"));
    assert(!valid_realtime_key("browser-session-token"));
    const json first_key{{"api_key","sk-test-project-one"}};
    const json second_key{{"api_key","sk-test-project-two"}};
    const auto scope=realtime_history_scope(first_key);
    assert(scope.size()==64 && scope.find_first_not_of("0123456789abcdef")==std::string::npos);
    assert(scope==realtime_history_scope(first_key));
    assert(scope!=realtime_history_scope(second_key));
}
