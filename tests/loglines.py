"""Sanitized copies of real SpecStory 2.17.0 debug log lines."""


def api_call(sid, jsonl=9347074, md=1948492, data=3962455, time="2026-11-30T18:04:36.943Z"):
    return (f'time={time} level=DEBUG msg="Cloud sync making API call" sessionId={sid} url=https://cloud.specstory.com/x '
            f'projectName=p name=n metadata="{{Title:t}}" jsonlSize={jsonl} mdSize={md} sessionDataSize={data} compressedSize=1 deviceId=d\n')


def ok(sid, time="2026-11-30T18:04:42.964Z"):
    return f'time={time} level=INFO msg="Cloud sync completed successfully" sessionId={sid} status=201 etag="\\"e\\""\n'


def skip(sid, local=1774223, server=2477425, time="2026-11-30T18:04:36.335Z"):
    return (f'time={time} level=INFO msg="Session already up-to-date on server (using preloaded sizes), skipping sync" '
            f'sessionId={sid} localSize={local} serverSize={server} serverSessionDataSize=4845860\n')


def checking(sid, local=3722557, server=2477425, time="2026-11-30T17:38:53.744Z"):
    return (f'time={time} level=DEBUG msg="Using preloaded size for sync check: local is larger or no SessionData blob" '
            f'sessionId={sid} localSize={local} serverSize={server} serverSessionDataSize=4845860\n')


def too_large(sid, limit=22020096, time="2026-11-30T17:39:02.792Z"):
    return (f'time={time} level=ERROR msg="Cloud sync API returned error" sessionId={sid} status=413 '
            f'responseBody="{{\\"success\\":false,\\"error\\":\\"Request body exceeds {limit}-byte limit for text with characters past U+00FF\\"}}"\n')


def server_error(sid, time="2026-11-30T17:39:02.792Z"):
    return f'time={time} level=ERROR msg="Cloud sync API returned error" sessionId={sid} status=500 responseBody="x"\n'
