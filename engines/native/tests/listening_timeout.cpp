#include "listening_timeout.hpp"
#include <cassert>
#include <chrono>

int main(){
    using namespace std::chrono;
    using Clock=ListeningTimeout::Clock;
    const auto start=Clock::time_point{};
    ListeningTimeout timer;timer.state(true);
    assert(!timer.expired(start,false));
    assert(!timer.expired(start+hours(1),false));
    timer.configure(120);
    assert(!timer.expired(start,false));
    assert(!timer.expired(start+seconds(119),false));
    timer.state(true);timer.configure(120); // Polling must not reset time.
    assert(timer.expired(start+seconds(120),false));
    timer.state(false);timer.state(true); // Transitions between audio ticks.
    assert(!timer.expired(start+seconds(121),false));
    assert(!timer.expired(start+seconds(240),false));
    assert(timer.expired(start+seconds(241),false));
    assert(!timer.expired(start+seconds(242),true)); // Audible output resets.
    assert(!timer.expired(start+seconds(250),false));
    assert(timer.expired(start+seconds(370),false));
    timer.configure(37);
    assert(!timer.expired(start+seconds(371),false));
    assert(!timer.expired(start+seconds(407),false));
    assert(timer.expired(start+seconds(408),false));
    timer.configure(0);
    assert(!timer.expired(start+hours(2),false));
    for(int seconds:{10,3600}){
        ListeningTimeout next;next.state(true);next.configure(seconds);
        assert(!next.expired(start,false));
        assert(!next.expired(start+std::chrono::seconds(seconds)-milliseconds(1),false));
        assert(next.expired(start+std::chrono::seconds(seconds),false));
    }
    auto path=std::filesystem::temp_directory_path()/
        ("alisa-idle-timeout-"+std::to_string(Clock::now().time_since_epoch().count()));
    assert(read_idle_timeout(path)==0);
    for(auto text:{"0\n","120\n"," 37\r\n","10","3600"}){
        {std::ofstream file(path);file<<text;}
        assert(read_idle_timeout(path)==std::stoi(text));
    }
    for(auto text:{"","-1","9","3601","120.5","true","120 junk","12\n34","+120",
                   "99999999999999999999999999999999999999999999999999"}){
        {std::ofstream file(path);file<<text;}
        assert(read_idle_timeout(path)==0);
    }
    std::filesystem::remove(path);
    assert(read_idle_timeout(path)==0);
}
