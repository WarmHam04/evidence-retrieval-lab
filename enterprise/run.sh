#!/bin/sh
set -eu
cd "$(dirname "$0")"
tools="$HOME/.local/share/sa-agentlink"
if [ -x "$tools/amazon-corretto-21.jdk/Contents/Home/bin/java" ]; then
    export JAVA_HOME="$tools/amazon-corretto-21.jdk/Contents/Home"
    export PATH="$JAVA_HOME/bin:$tools/apache-maven-3.9.9/bin:$PATH"
    export MAVEN_OPTS="${MAVEN_OPTS:-} -Dmaven.repo.local=$tools/repo"
fi
mvn -B -ntp verify
project="evidence-demo-$$"
server=""
cleanup() {
    if [ -n "$server" ]; then kill "$server" 2>/dev/null || true; fi
    docker compose -p "$project" down -v
}
trap cleanup EXIT
docker compose -p "$project" up -d --wait
java -jar target/evidence-service-1.0.0.jar >target/server.log 2>&1 &
server=$!
python3 smoke.py || { tail -60 target/server.log; exit 1; }
python3 stress.py || { tail -60 target/server.log; exit 1; }
if [ "${1:-}" = "--serve" ]; then
    echo "Ready at http://127.0.0.1:18081, press Ctrl-C to stop"
    wait "$server"
fi
