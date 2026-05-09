# Executor Context

## Current Time
- Now: {current_time}
- Timezone: {timezone}

## Incident Snapshot
- System: {system}
- Service / Component: {service} ({component})
- Alarm window: {start_time} → {end_time}

## Current Task
- Task: {task_name}
- Focus: {investigation_focus}

Use this context — the planner has already gathered it. Do not re-discover the
alarm window or component unless `list_components()` is needed to disambiguate.
