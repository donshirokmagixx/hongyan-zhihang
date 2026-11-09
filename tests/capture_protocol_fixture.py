"""Short-lived synthetic line protocol peer; no simulator imports."""
import json
import sys
import time

mode = sys.argv[1]
for line in sys.stdin:
    request = json.loads(line)
    if mode == 'timeout':
        time.sleep(2)
    response = dict(requestId='wrong' if mode=='wrong' else request['requestId'],
                    packet=dict(request['context'],artifactBytes=0,observationId='synthetic'))
    for _ in range(3 if mode=='duplicate' else 1):
        print(json.dumps(response),flush=True)
