#include "live.hpp"
#include <cassert>

int main() {
    assert(live_voices().count("brise") && !live_voices().count("breeze"));
    const auto history = json::array({{{"role","user"},{"text","Первый вопрос"}}});
    const auto session = create_live_session("gpt-live-1.1", "brise", "gpt-6-luna", history);
    assert(session["model"]=="gpt-live-1.1" && session["store"]==false);
    assert(session["audio"]["output"]["voice"]=="brise" && !session["audio"].contains("format"));
    assert(session["input"][0]["content"][0]["text"]=="Первый вопрос");
    assert(session["delegation"]["responses"]["tools"][0]["type"]=="web_search");
    assert(!create_live_session("gpt-live-1.1","brise","",history).contains("delegation"));

    LiveTranscript transcript;
    transcript.append(false,{{"delta","Вопрос"},{"start_ms",100},{"end_ms",310}});
    transcript.append(true,{{"delta","Угу"},{"start_ms",240},{"end_ms",350}});
    transcript.append(false,{{"delta"," продолжается"},{"start_ms",320},{"end_ms",400}});
    auto resumed = transcript.context(history,true);
    assert(resumed.size()==3 && resumed[1]["text"]=="Вопрос продолжается" && resumed[2]["text"]=="Угу");
    assert(transcript.context(history,false).size()==2);
    for(int i=1; i<=24; ++i)
        transcript.append(false,{{"delta",std::string(1024,'a')},{"start_ms",1000*i},{"end_ms",1000*i+100}});
    assert(transcript.context(history,true).dump(2).size()<8192);
    transcript.append(false,{{"delta",std::string(8192,'\\')+"конец"},{"start_ms",26000},{"end_ms",26100}});
    const auto capped=transcript.context(history,true);
    assert(capped.dump(2).size()<8192 && capped.back()["text"].get<std::string>().find("конец")!=std::string::npos);

    LiveWebSearch search;
    const auto event = [&](json nested) {search.receive({{"delegation_id","task"},{"event",std::move(nested)}});};
    event({{"type","response.created"}});
    assert(search.status()["pending"]==true);
    event({{"type","response.output_item.done"},{"item",{{"type","web_search_call"},{"status","completed"}}}});
    const json url = {{"type","url_citation"},{"url","https://science.nasa.gov/mars/facts/"},
                      {"title","NASA"},{"end_index",11}};
    const json text = {{"type","output_text"},{"text","Марс и NASA"},{"annotations",json::array({url})}};
    event({{"type","response.output_item.done"},{"item",{{"type","message"},{"content",json::array({text})}}}});
    event({{"type","response.completed"},{"response",{{"id","backend"}}}});
    const auto completed=search.status();
    assert(completed["pending"]==false && completed["completed"]==1);
    assert(completed["last_result"]["sources"][0]["url"]==url["url"]);
    event({{"type","response.created"}});
    event({{"type","response.output_item.done"},{"item",{{"type","message"},{"content",std::string(33*1024,'a')}}}});
    search.finish();
    assert(search.status()["pending"]==false && search.status()["cancelled"]==1);
}
