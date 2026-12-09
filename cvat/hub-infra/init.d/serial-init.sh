# Sourced by backend_entrypoint.sh before it runs its subcommands.
# Server pods start side by side during a rolling update, and each runs "init" (Django,
# Redis and ClickHouse migrations). Run it in one pod at a time under a Postgres advisory
# lock; the pods that wait find the migrations applied and finish at once.
eval "$(declare -f cmd_init | sed '1s/^cmd_init/cmd_init_unlocked/')"

cmd_init() {
    wait_for_db
    python /opt/hub-infra/serial_init.py "$0" init_unlocked
}
