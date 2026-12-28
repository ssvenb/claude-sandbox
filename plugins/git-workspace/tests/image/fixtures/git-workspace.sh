# An origin: main, plus the branch of an earlier run to resume.
git init -q --bare -b main /srv/origin.git
git clone -q /srv/origin.git /tmp/seed 2>/dev/null
cd /tmp/seed
git -c user.name=seed -c user.email=seed@e2e commit -q --allow-empty -m "initial"
git push -q origin HEAD:main
git -c user.name=seed -c user.email=seed@e2e commit -q --allow-empty -m "previous work"
git push -q origin HEAD:refs/heads/an-agent/20251231-dead01
cd /
rm -rf /tmp/seed
chown -R node:node /srv/origin.git
