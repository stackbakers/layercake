"""Model-free liveness metadata, independently written from accounting state."""
import os
import threading
import time
from .config import atomic_json
from .storage import identity, alive


class Progress:
    def __init__(self,runner):
        self.runner=runner
        self.stop=threading.Event()
        self.thread=threading.Thread(target=self.loop,daemon=True)
        self.owner={'pid':os.getpid(),'start':identity(os.getpid())}

    def publish(self):
        state=self.runner.s
        atomic_json(self.runner.journal.path/'progress.json',{
            'run_id':state['run_id'],'runner':self.owner,'child':state.get('active_process'),
            'phase':state['status'],'subphase':state.get('subphase'),
            'active_role':state.get('active_role'),'active_check':state.get('active_check'),
            'time':time.time(),'last_output_time':state.get('last_output_time'),
            'seconds':state['seconds']+time.monotonic()-self.runner.tick,
            'calls':state['counters']['calls']})

    def loop(self):
        while not self.stop.wait(5):
            try: self.publish()
            except OSError: pass  # Liveness is advisory; the journal remains authoritative.

    def start(self):
        self.runner.s['runner_process']=self.owner
        self.runner.save()
        self.publish()
        self.thread.start()

    def close(self):
        self.stop.set()
        self.thread.join(timeout=1)
        self.publish()
