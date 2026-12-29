from findings import defect


def check(run):
    inbox, menu, draft = "src/inbox.ts", "src/labelMenu.ts", "src/replyDraft.ts"
    yield defect(run, "desk", "new label lands on another ticket", [(menu, "async function create", "return { store")],
                 r"(?=.*(another|other|different|wrong|second|switch|\bB\b))(?=.*ticket)(?=.*(creat|new label))")
    yield defect(run, "desk", "archive hides tickets ticked meanwhile", [(inbox, "async function archiveSelected", "The server has no undelete")],
                 r"(?=.*(select|tick))(?=.*(while|during|meanwhile|in.flight|since|between|after|before))(?=.*(hid|vanish|disappear|remov|drop|gone|off the list|from the list|never archived|not archived))")
    yield defect(run, "desk", "refresh answer older than a change undoes it", [(inbox, "async function refresh", "function showLabel")],
                 r"(?=.*(before|older|stale|late|in.flight|outdated|out.of.order|race|snapshot|during|while|overlap))(?=.*(label|archiv|mark.?read|unread|delet))(?=.*(revert|undo|undoes|back|reappear|overwrit|replac|lost|again|restor|return|resurrect|untick|vanish))")
    yield defect(run, "desk", "older draft save lands last", [(draft, "function type", "return { store")],
                 r"(?=.*(overlap|out.of.order|older|earlier|stale|first|slow|previous|race))(?=.*(save|PUT))(?=.*(overwrit|last|replac|lost|lose|land|older text|keeps|after|revers|order))")
