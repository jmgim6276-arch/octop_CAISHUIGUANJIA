package main

import "sync"

// The Windows customer backend can import its dependencies while WebView2 is
// starting. Never navigate or send status events to an uninitialised window.
// Only the latest boot action matters (a failure or navigation replaces progress).
type startupWindow struct {
	mu      sync.Mutex
	ready   bool
	pending func()
}

func (s *startupWindow) post(action func()) {
	if s != nil {
		s.mu.Lock()
		if !s.ready {
			s.pending = action
			s.mu.Unlock()
			return
		}
		s.mu.Unlock()
	}
	action()
}

func (s *startupWindow) open() {
	for {
		s.mu.Lock()
		action := s.pending
		s.pending = nil
		s.ready = action == nil
		s.mu.Unlock()
		if action == nil {
			return
		}
		// A navigation may emit another status. Drain it before allowing
		// direct dispatch and never hold the lock across framework calls.
		action()
	}
}
