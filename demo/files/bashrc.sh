
# demo recording: plain prompt, no IPs
PS1='\[\e[1;32m\]\u@\h\[\e[0m\]:\[\e[1;34m\]\w\[\e[0m\]\$ '
export KUBECONFIG=$HOME/.kube/config
# the demo driver reads the last command's exit code (demo/clip_pack.py)
PROMPT_COMMAND='echo $? > ~/.last_rc'
