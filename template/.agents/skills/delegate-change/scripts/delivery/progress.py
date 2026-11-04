"""Model-free liveness metadata, independently written from accounting state."""
import os
import threading
import time
from .config import DeliveryError, atomic_json, read_json
from .storage import identity, alive


def live_progress(repo, state):
    """Read advisory metadata outside deletable runs, without opening artifacts."""
    try:
        value = read_json(repo.data/'progress'/(state['run_id']+'.json'))
        owner = state.get('runner_process')
        if (value.get('run_id') == state['run_id'] and owner
                and value.get('runner') == owner and alive(owner)):
            return value
    except (DeliveryError, OSError, ValueError, TypeError, AttributeError):
        pass
    return None


class Progress:
    def __init__(self,runner):
        self.runner=runner
        self.stop=threading.Event()
        self.thread=threading.Thread(target=self.loop,daemon=True)
        self.owner={'pid':os.getpid(),'start':identity(os.getpid())}

    def publish(self):
        state=self.runner.s
        value = {
            'run_id':state['run_id'],'runner':self.owner,'child':state.get('active_process'),
            'phase':state['status'],'subphase':state.get('subphase'),
            'active_role':state.get('active_role'),'active_check':state.get('active_check'),
            'time':time.time(),'last_output_time':state.get('last_output_time'),
            'seconds':state['seconds']+time.monotonic()-self.runner.tick,
            'calls':state['counters']['calls'],
            'gate_invocations':state.get('gate_invocations',0),
            'reuse_count':state.get('reuse_count',0),
            'outstanding_checks':state.get('outstanding_checks',[]),
            'blocker':state.get('reason')}
        # This protected metadata is never a whole-run deletion target. Readers
        # need no artifact lock; replacement is atomic and ownership is checked.
        atomic_json(self.runner.repo.data/'progress'/(state['run_id']+'.json'), value)
        atomic_json(self.runner.journal.path/'progress.json', value)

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
