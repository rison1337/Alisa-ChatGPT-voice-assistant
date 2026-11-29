#include "realtime_search.hpp"
#include <cassert>
#include <thread>

int main() {
    const auto definition = create_realtime_session("gpt-realtime-2.1-mini", "cedar", true, true);
    assert(definition["tools"][0]["type"] == "function");
    assert(definition["tools"][0]["name"] == "search_web");
    const auto disabled = create_realtime_session("gpt-realtime-2.1-mini", "cedar", true, false);
    assert(!disabled.contains("tools"));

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
    auto earlier = annotation;
    earlier["end_index"] = 3;
    const json result = {{"status", "completed"}, {"output", json::array({
        {{"type", "web_search_call"}, {"status", "completed"}},
        {{"type", "message"}, {"content", json::array({
            {{"type", "output_text"}, {"text", "Год на Марсе"}, {"annotations", json::array({annotation, annotation, earlier,
                {{"type", "url_citation"}, {"url", "javascript:alert(1)"}, {"title", "unsafe"}},
                {{"type", "url_citation"}, {"url", "https://"}, {"title", "missing host"}},
                {{"type", "url_citation"}, {"url", "https://someone@example.org/"}, {"title", "userinfo"}}})}}
        })}}
    })}};
    const auto cite = parse_search_response(result);
    assert(cite["ok"] == true && cite["answer"] == "Год на Марсе");
    assert(cite["sources"].size() == 2 && cite["sources"][0]["end_index"] == 8);
    assert(cite["sources"][1]["end_index"] == 3);
    auto uncited = result;
    uncited["output"].erase(0);
    assert(parse_search_response(uncited)["ok"] == false);
    auto feeds = result;
    feeds["output"][1]["content"][0]["annotations"] = json::array();
    assert(parse_search_response(feeds)["ok"] == false);
    feeds["output"][0]["action"] = {{"type", "search"}, {"sources", json::array({
        {{"type", "api"}, {"name", "oai-weather"}}, {{"type", "api"}, {"name", "oai-weather"}}
    })}};
    const auto feed = parse_search_response(feeds);
    assert(feed["ok"] == true && feed["sources"].empty());
    assert(feed["api_sources"] == json::array({"oai-weather"}));
    feeds["output"][0]["action"]["sources"].push_back(
        {{"type", "url"}, {"url", "https://science.nasa.gov/mars/facts/"}});
    const auto consulted = parse_search_response(feeds);
    assert(consulted["ok"] == true && consulted["sources"].size() == 1);
    assert(!consulted["sources"][0].contains("end_index"));
    auto missing_metadata = result;
    auto &citations = missing_metadata["output"][1]["content"][0]["annotations"];
    citations = json::array({annotation});
    citations[0]["title"] = nullptr;
    citations[0]["end_index"] = nullptr;
    const auto with_defaults = parse_search_response(missing_metadata);
    assert(with_defaults["sources"][0]["title"] == annotation["url"]);
    assert(with_defaults["sources"][0]["end_index"] == 12);
    const auto output = realtime_search_output("call_one", cite);
    assert(output["item"]["type"] == "function_call_output" && output["item"]["call_id"] == "call_one");
    assert(json::parse(output["item"]["output"].get<std::string>()) == cite);

    // Interrupt before dispatch and after dispatch but before publication.
    RealtimeWebSearch search;
    std::vector<json> events;
    const auto poll = [&] {
        search.poll({{"api_key", "unused-fixture"}}, "gpt-6-luna",
                    [&](const json &item) { events.push_back(item); });
    };
    const auto check_cancelled = [&] {
        for (int i = 0; i < 100 && events.empty(); ++i) {
            poll();
            std::this_thread::sleep_for(std::chrono::milliseconds(2));
        }
        assert(events.size() == 1);
        assert(json::parse(events[0]["item"]["output"].get<std::string>())["error"] == "cancelled");
        assert(!search.status().contains("last_result"));
        events.clear();
    };
    response["output"] = json::array({call});
    search.enqueue(response, search.current_turn());
    search.cancel();
    check_cancelled();
    assert(search.status()["cancelled"] == 1);

    response["output"][0]["arguments"] = R"({"query":""})";
    search.enqueue(response, search.current_turn());
    poll();
    assert(events.empty());
    search.cancel();
    check_cancelled();
    assert(search.status()["cancelled"] == 2);
}
