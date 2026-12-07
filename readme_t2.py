import re,pathlib
p=pathlib.Path('README.md'); s=p.read_text()
def sub(post,pre):
    global s
    pat=r'\s+'.join(re.escape(w) for w in post.split())
    m=re.search(pat,s); assert m, post[:50]
    s=s[:m.start()]+pre+s[m.end():]
sub('denies a forked subagent that is asked to implement an issue, to commit, push or open a PR, or to run `git worktree add` (see Session hooks)',
    'denies a forked subagent that is handed an issue to implement, a worktree with its branch, or a `git worktree add` (see Session hooks)')
sub('''whose description or prompt asks it to implement a named issue, to commit, push or open a PR, or to run `git worktree add`. A negated ask ("do not commit or open a PR"), a branch, an existing worktree or a quoted mention of the command denies nothing. It reads phrases, so an ask worded in a way it does not know goes through. A fork inherits''',
    '''whose description or prompt hands it an issue to
implement, a worktree with its branch, or a `git worktree add` to run. A fork
inherits''')
p.write_text(s)
