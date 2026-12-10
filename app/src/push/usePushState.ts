import { useEffect, useState } from 'react';
import { PushController, PushState } from './pushController';

/** Subscribe to the local push state without exposing registration details. */
export function usePushState(push?: PushController): PushState | undefined {
  const [state, setState] = useState<PushState | undefined>(() =>
    push?.getState(),
  );

  useEffect(() => {
    if (!push) {
      setState(undefined);
      return undefined;
    }
    setState(push.getState());
    return push.subscribe(() => setState(push.getState()));
  }, [push]);

  return state;
}
