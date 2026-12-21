import sys, os, time, grpc
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "gen"))
from sc.game.telemetry.v1 import api_pb2, api_pb2_grpc

addr = "127.0.0.1:2942"
cases = {
    "wrong": [("authorization", "Bearer definitely-wrong-pass")],
    "none": [],
    "lowercase": [("authorization", "bearer definitely-wrong-pass")],
}

for name, md in cases.items():
    print("=== case:", name)
    try:
        with grpc.insecure_channel(addr) as ch:
            stub = api_pb2_grpc.GameTelemetryServiceStub(ch)
            try:
                it = stub.TelemetryStream(api_pb2.TelemetryStreamRequest(), metadata=tuple(md), timeout=4)
                for r in it:
                    print("  got frame seq", r.header.sequence)
                    break
            except grpc.RpcError as e:
                print("  code:", e.code(), "| details:", repr(e.details()))
    except Exception as e:
        print("  channel error:", type(e).__name__, e)

    print("  -- ListTriggerableActions:")
    try:
        with grpc.insecure_channel(addr) as ch:
            stub = api_pb2_grpc.GameTelemetryServiceStub(ch)
            r = stub.ListTriggerableActions(api_pb2.ListTriggerableActionsRequest(), metadata=tuple(md), timeout=4)
            print("   actions:", len(r.actions))
    except grpc.RpcError as e:
        print("   code:", e.code(), "| details:", repr(e.details()))
    time.sleep(0.3)
