package main

func processInbox(wire *protocol) error {
	for range 50 {
		var task struct {
			Task    *bool `json:"task"`
			Attempt int   `json:"attempt"`
		}
		if err := wire.call(map[string]string{"type": "reserve"}, &task); err != nil {
			return err
		}
		if task.Task == nil {
			return errProtocol
		}
		if !*task.Task {
			return nil
		}
		if task.Attempt < 1 {
			return errProtocol
		}
		status, err := executeTask(wire)
		if err != nil {
			return err
		}
		delay := 0
		if status == "retry" {
			if task.Attempt >= 8 {
				status = "rejected"
			} else {
				delay = min(900, 5<<(task.Attempt-1))
			}
		}
		if err := wire.confirm(map[string]any{"type": "finish", "status": status, "delay": delay}); err != nil {
			return err
		}
	}
	return nil
}

func executeTask(wire *protocol) (string, error) {
	for _, step := range []string{"authorize", "write"} {
		var reply struct {
			Status string `json:"status"`
		}
		if err := wire.call(map[string]string{"type": step}, &reply); err != nil {
			return "", err
		}
		switch reply.Status {
		case "ok":
			continue
		case "retry", "conflict", "rejected":
			return reply.Status, nil
		case "deferred":
			if step == "write" {
				return reply.Status, nil
			}
		}
		return "", errProtocol
	}
	return "applied", nil
}
