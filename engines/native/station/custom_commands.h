/* Validated exact commands, one decimal action + tab + UTF-8 phrase per line. */
static int configured_command(const char *value) {
    const char *path=getenv("ALISA_COMMANDS_FILE");
    if(!path||!*path)return -1;
    int fd=open(path,0);if(fd<0)return 0;
    char data[4097];long n=read(fd,data,4096);close(fd);
    if(n<=0||n>=4096)return 0;data[n]=0;
    char *line=data;
    for(long i=0;i<=n;++i)if(data[i]=='\n'||data[i]==0){
        data[i]=0;
        if(line[0]>='1'&&line[0]<='4'&&line[1]=='\t'&&!strcmp(line+2,value))return line[0]-'0';
        line=data+i+1;
    }
    return 0;
}

static int family_command(const char *value) {
    if (strlen(value) < sizeof("привет это ") - 1 ||
        memcmp(value, "привет это ", sizeof("привет это ") - 1)) return 0;
    const char *path = getenv("ALISA_FAMILY_GREETING_FILE");
    if (!path || !*path) return 0;
    int fd = open(path, 0);
    if (fd < 0) return 0;
    char data[4097];
    long size = read(fd, data, sizeof(data) - 1);
    close(fd);
    if (size <= 0 || size >= 4096) return 0;
    data[size] = 0;
    char *line = data;
    for (long i = 0; i < size; ++i) {
        if (data[i] != '\n') continue;
        data[i] = 0;
        const char *separator = line;
        int id = 0;
        while (separator < data + i && separator - line < 9 &&
               *separator >= '0' && *separator <= '9') {
            id = id * 10 + *separator - '0';
            ++separator;
        }
        if (id >= 10 && *separator == '\t' && !strcmp(separator + 1, value)) return id;
        line = data + i + 1;
    }
    return 0;
}
