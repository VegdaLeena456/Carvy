import { createContext, useContext } from 'react';

export const CarvyBridgeContext = createContext(null);

export function useCarvyBridge() {
  const bridge = useContext(CarvyBridgeContext);
  if (!bridge) {
    throw new Error('useCarvyBridge must be used inside CarvyBridgeContext');
  }
  return bridge;
}
