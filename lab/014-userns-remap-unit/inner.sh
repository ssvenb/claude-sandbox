#!/bin/sh
# ASM-14, run as root inside the dind "host" whose dockerd has userns-remap. It plays root's system unit:
# the exact `docker run` of findings/07-redesign.md 7.5, then the same without --userns host.
set -u
U=999; NAME=name; H=/home/$NAME; IMG=claude-sandbox-host:$NAME
echo "--- host: $(cat /proc/self/uid_map | tr -s ' ')  (the dind container's own map)"
docker info --format 'dockerd {{.ServerVersion}}, security options: {{.SecurityOptions}}'
echo "--- /etc/subuid: $(cat /etc/subuid)"
python3 /lab/peercred_server.py /run/claude-sandbox/peer.sock > /tmp/peer.log 2>&1 &
python3 -I /lab/broker/broker.py --user $NAME > /tmp/broker.log 2>&1 &
sleep 2
ls -ln /run/claude-sandbox/
create='{"name":"lab014-agent","image":"'$IMG'","mounts":[{"source":"'$H'/lab014/run1","target":"/run/x"}],"command":["cat","/run/x/f"],"network":"none"}'
unit() {  # the unit's docker run, its extra flags first
  docker run --rm --name claude-sandbox-host-$NAME "$@" \
    --user $U:$U --network host --init --cap-drop ALL --security-opt no-new-privileges \
    -e HOME=$H -v $H:$H -v /tmp:/tmp -v /run/claude-sandbox:/run/claude-sandbox \
    -v /usr/local/share/ca-certificates:/usr/local/share/ca-certificates:ro \
    -v /lab:/lab:ro $IMG python3 /lab/client.py /run/claude-sandbox/peer.sock /run/claude-sandbox/broker.sock sandbox.create "$create"
}
echo; echo "=== (a) root's unit as sketched: --userns host"
rm -rf $H/lab014
unit --userns host 2>&1; sleep 1; cat /tmp/peer.log; : > /tmp/peer.log
echo "  on the host: $(ls -ln $H/lab014/run1/f 2>&1)"
echo "  start the agent container the broker created:"
su $NAME -s /bin/sh -c "python3 -c '
import json,socket,base64
c=socket.socket(socket.AF_UNIX); c.connect(\"/run/claude-sandbox/broker.sock\")
c.sendall((json.dumps({\"v\":1,\"op\":\"sandbox.start\",\"args\":{\"id\":\"lab014-agent\",\"attach\":True}})+\"\\n\").encode())
for l in c.makefile(\"rb\"):
    m=json.loads(l); [m.__setitem__(k, base64.b64decode(m[k]).decode().strip()) for k in (\"out\",\"err\") if k in m]; print(\"   \",m)
'"
docker rm -f lab014-agent >/dev/null 2>&1
echo; echo "=== (b) the alternative: the same flags without --userns host"
rm -rf $H/lab014
unit 2>&1; sleep 1; cat /tmp/peer.log; : > /tmp/peer.log
echo "  on the host: $(ls -ln $H/lab014/run1/f 2>&1)"
echo; echo "=== (b2) the alternative that docker accepts: without --userns host and without --network host"
docker rm -f lab014-agent >/dev/null 2>&1; rm -rf $H/lab014
docker run --rm --user $U:$U --init --cap-drop ALL --security-opt no-new-privileges \
    -e HOME=$H -v $H:$H -v /tmp:/tmp -v /run/claude-sandbox:/run/claude-sandbox -v /lab:/lab:ro $IMG \
    python3 /lab/client.py /run/claude-sandbox/peer.sock /run/claude-sandbox/broker.sock sandbox.create "$create" 2>&1
sleep 1; cat /tmp/peer.log; : > /tmp/peer.log
echo "  on the host: $(ls -ln $H/lab014/run1/f 2>&1)"
echo "  and a file the remapped container may write (/tmp): owner on the host:"
docker run --rm --user $U:$U -v /tmp:/tmp $IMG sh -c 'touch /tmp/lab014-remapped' && ls -ln /tmp/lab014-remapped; rm -f /tmp/lab014-remapped
echo; echo "=== (c) without --userns host and without --network host: is the container remapped?"
docker run --rm --user $U:$U -v /lab:/lab:ro $IMG sh -c 'cat /proc/self/uid_map' 2>&1 | sed 's/^/  uid_map: /'
echo; echo "=== (d) with --userns host: the uid map is the host's"
docker run --rm --userns host --user $U:$U $IMG sh -c 'cat /proc/self/uid_map' 2>&1 | sed 's/^/  uid_map: /'
echo; echo "--- broker log:"; cat /tmp/broker.log
