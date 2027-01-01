docker ps -aq | xargs -r docker rm -f >/dev/null; docker volume ls -q | xargs -r docker volume rm >/dev/null; docker network ls -q --filter name=lab0 | xargs -r docker network rm >/dev/null
docker run --rm -v /var/tmp:/t alpine:3.22 sh -c 'rm -rf /t/lab*'; ls /var/tmp; docker images --format "{{.Repository}}:{{.Tag}}"; pgrep -af 'job|openshell' | head
