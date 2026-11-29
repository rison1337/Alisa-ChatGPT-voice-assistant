#include "realtime_search.hpp"
#include <cassert>
#include <thread>

int main() {
    const auto definition = create_realtime_session("gpt-realtime-2.1-mini", "cedar", true);
    assert(definition["tools"][0]["type"] == "function");
    assert(definition["tools"][0]["name"] == "search_web");
    assert(definition["parallel_tool_calls"] == false);

    json call = {{"type", "function_call"}, {"name", "search_web"}, {"call_id", "call_one"},
                 {"arguments", R"({"query":"Mars facts from NASA"})"}};
    json response = {{"status", "completed"}, {"output", json::array({call, call})}};
    auto calls = realtime_search_calls(response);
    assert(calls.size() == 1 && calls[0].id == "call_one" && calls[0].query == "Mars facts from NASA");
    response["status"] = "cancelled";
    assert(realtime_search_calls(response).empty());
    response["status"] = "completed";
    response["output"][0]["arguments"] = R"({"query":123})";
    assert(realtime_search_calls(response)[0].query.empty());

    const json annotation = {{"type", "url_citation"}, {"url", "https://science.nasa.gov/mars/facts/"},
                             {"title", "NASA"}, {"end_index", 8}};
    const json result = {{"status", "completed"}, {"output", json::array({
        {{"type", "web_search_call"}, {"status", "completed"}},
        {{"type", "message"}, {"content", json::array({
            {{"type", "output_text"}, {"text", "Год на Марсе"}, {"annotations", json::array({annotation, annotation,
                {{"type", "url_citation"}, {"url", "javascript:alert(1)"}, {"title", "unsafe"}}})}}
        })}}
    })}};
    const auto cite = parse_search_response(result);
    assert(cite["ok"] == true && cite["answer"] == "Год на Марсе");
    assert(cite["sources"].size() == 1 && cite["sources"][0]["end_index"] == 8);
    auto uncited = result;
    uncited["output"].erase(0);
    assert(parse_search_response(uncited)["ok"] == false);
    const auto output = realtime_search_output("call_one", cite);
    assert(output["item"]["type"] == "function_call_output" && output["item"]["call_id"] == "call_one");
    assert(json::parse(output["item"]["output"].get<std::string>()) == cite);

    // Interrupt a queued call. The valid query must never reach the network,
    // and a result from the previous turn must not create a spoken response.
    RealtimeWebSearch search;
    response["output"] = json::array({call});
    search.enqueue(response, search.current_turn());
    search.cancel();
    std::vector<json> events;
    for (int i = 0; i < 100 && events.empty(); ++i) {
        search.poll({{"api_key", "unused-fixture"}}, [&](const json &item) { events.push_back(item); });
        std::this_thread::sleep_for(std::chrono::milliseconds(2));
    }
    assert(events.size() == 1);
    assert(json::parse(events[0]["item"]["output"].get<std::string>())["error"] == "cancelled");
    assert(search.status()["cancelled"] == 1);
}
