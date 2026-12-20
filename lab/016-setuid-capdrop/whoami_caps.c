#define _GNU_SOURCE
/* ASM-16: prints real/effective/saved uid and the capability sets, then tries what only root could:
   setuid(0), read /etc/shadow, chown a file to root. Installed setuid-root in the image. */
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include <fcntl.h>
#include <errno.h>
int main(int argc, char **argv) {
    uid_t r, e, s; getresuid(&r, &e, &s);
    printf("    ruid=%d euid=%d suid=%d", r, e, s);
    FILE *f = fopen("/proc/self/status", "r"); char line[256];
    while (f && fgets(line, sizeof line, f))
        if (!strncmp(line, "Cap", 3) || !strncmp(line, "NoNewPrivs", 10)) { line[strcspn(line, "\n")] = 0; printf(" | %s", line); }
    printf("\n");
    int fd = open("/etc/shadow", O_RDONLY);
    printf("    open /etc/shadow: %s\n", fd >= 0 ? "OK (root's file read)" : strerror(errno));
    if (argc > 1) {
        int w = open(argv[1], O_CREAT | O_WRONLY, 0644);
        printf("    create %s: %s\n", argv[1], w >= 0 ? "OK (written as this euid)" : strerror(errno));
    }
    printf("    setuid(0): %s\n", setuid(0) == 0 ? "OK (became root)" : strerror(errno));
    return 0;
}
