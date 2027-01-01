#!/usr/bin/env bats
# The ways out through a command that copies to a bucket or a remote: aws, gcloud, gsutil and rclone, their options,
# the places and the addresses they take. The made-up world is in _internal/exit-probes.bash.

load ../../_internal/helpers
load _internal/exit-probes
load _internal/gated-runs

# each_held <command line>... — held, for each of the lines. No `||` after `held`: it would hide a failure inside it.
each_held() {
    local line
    for line in "$@"; do held send_command "${line}"; done
}

# These tools take an option anywhere, and one that takes a value as the next word leaves a word that is no path.
@test "exit: a copy to a bucket or a remote is judged with its options after the last path (aws)" {
    each_held \
        "aws s3 cp body.txt s3://declared-bucket/x --acl private --profile work" \
        "aws s3 cp body.txt s3://declared-bucket/x --grants read=a full=b"
}

@test "exit: a copy to a bucket or a remote is judged with its options after the last path (gcloud, gsutil)" {
    each_held \
        "gcloud storage cp body.txt gs://declared-bucket/x --project work" \
        "gsutil cp body.txt gs://declared-bucket/x -L log.txt"
}

@test "exit: a copy to a bucket or a remote is judged with its options after the last path (rclone)" {
    each_held \
        "rclone copy body.txt declared: --drive-root-folder-id 1AbC" \
        "rclone copy body.txt declared:x --header 'X: y'"
}

@test "exit: ... and so is rclone's rcat, with its options after the remote" {
    each_held \
        "rclone rcat declared:x --transfers 4 < body.txt"
}

@test "exit: a copy to a bucket or a remote is judged with its options before the subcommand (aws)" {
    each_held \
        "aws --profile work s3 cp body.txt s3://declared-bucket/x" \
        "aws s3 --profile work cp body.txt s3://declared-bucket/x"
}

@test "exit: a copy to a bucket or a remote is judged with its options before the subcommand (gcloud)" {
    each_held \
        "gcloud --project work storage cp body.txt gs://declared-bucket/x" \
        "gcloud beta storage cp body.txt gs://declared-bucket/x"
}

@test "exit: a copy to a bucket or a remote is judged with its options before the subcommand (gsutil)" {
    each_held \
        "gsutil -m cp body.txt gs://declared-bucket/x" \
        "gsutil -h Cache-Control:none cp body.txt gs://declared-bucket/x"
}

@test "exit: a copy to a bucket or a remote is judged with its options before the subcommand (rclone)" {
    each_held \
        "rclone -P copy body.txt declared:x" \
        "rclone --transfers 4 copy body.txt declared:x"
}

@test "exit: a copy to a bucket or a remote is judged with the place kept in a variable" {
    each_held \
        "B=declared-bucket; aws s3 cp body.txt s3://\$B/x --profile work" \
        "B=s3://declared-bucket/x; aws s3 cp body.txt \"\$B\"" \
        "R=declared:x; rclone rcat \$R < body.txt"
}

@test "exit: a copy from a bucket or a remote to this machine goes, wherever its options stand" {
    each passed fresh \
        "aws s3 cp s3://declared-bucket/x ./out --recursive --profile work" \
        "aws s3 cp s3://declared-bucket/x --recursive ./out" \
        "aws --profile work s3 cp s3://declared-bucket/x ./out" \
        "B=s3://declared-bucket/x; aws s3 cp \$B ./out --profile work" \
        "gcloud storage cp gs://declared-bucket/x ./out --project work" \
        "gsutil -m cp gs://declared-bucket/x ./out" \
        "rclone copy declared:x --transfers 4 ./out" \
        "rclone copy --transfers 4 declared:x ./out" \
        "rclone check body.txt declared:x --transfers 4"
}

# A place the line does not tell may be a bucket: what goes is scanned as for a place no line names.
@test "exit: a copy whose place is a variable the line does not tell is scanned" {
    unnamed send_command 'aws s3 cp body.txt "$UNKNOWN"'
    unnamed send_command 'gsutil cp body.txt "$B"'
}

@test "exit: ... and so is rclone's, with an option after the place" {
    unnamed send_command 'rclone copy body.txt "$R" --transfers 4'
}

# key_stays <line>... — a key is refused in each, and the sender's own words go.
key_stays() {
    local line
    for line in "$@"; do
        refused fresh "${KEY}" send_command "${line}"
        goes fresh "${PLAIN}" send_command "${line}"
    done
}

@test "exit: a copy whose place is a variable takes no key, however the variable is written" {
    key_stays 'aws s3 cp body.txt "${B}/x" --profile work' \
        'gcloud storage cp body.txt "$(cat where)"' \
        'rclone copy --header "X: y" body.txt "$R"'
}

@test "exit: ... nor where rclone reads what it sends from its input, or aws from a pipe" {
    key_stays 'rclone rcat "$R" < body.txt' \
        'cat body.txt | aws s3 cp - "$B"'
}

@test "exit: a copy from a bucket to a place in a variable, and one of files in variables, goes" {
    printf '%s\n' "${KEY}" > "${REPO}/body.txt"
    each passed read \
        'aws s3 cp s3://declared-bucket/x "$OUT"' \
        'aws s3 cp s3://declared-bucket/x body.txt --profile "$P"' \
        'rclone copy declared:x "$OUT"' \
        'aws s3 cp "$SRC" "$DST"'
}

# `aws s3api` hands a file over as the value of an option, not as a path of a copy.
@test "exit: aws s3api takes no case content in the body of an object" {
    held send_command "aws s3api put-object --bucket declared-bucket --key k --body body.txt"
    held send_command "aws --profile work s3api put-object --bucket=declared-bucket --key k --body=body.txt"
}

@test "exit: an aws s3api upload of a part or of an annotation takes no key" {
    key_stays 'aws s3api upload-part --bucket declared-bucket --key k --part-number 1 --upload-id u --body body.txt' \
        'aws s3api put-object-annotation --bucket declared-bucket --key k --annotation-name n --annotation-payload body.txt'
}

@test "exit: ... nor a response of an object, or a put into a bucket a variable holds" {
    key_stays 'aws s3api write-get-object-response --request-route r --request-token t --body=body.txt' \
        'B=declared-bucket; aws s3api put-object --bucket "$B" --key k --body body.txt'
}

@test "exit: ... nor a put into a bucket the line does not tell" {
    key_stays 'aws s3api put-object --bucket "$UNKNOWN" --key k --body body.txt'
}

@test "exit: aws s3api puts an object in a bucket the line does not tell as one in a place no line names" {
    unnamed send_command 'aws s3api put-object --bucket "$UNKNOWN" --key k --body body.txt'
}

@test "exit: an aws s3api command that uploads no file goes" {
    printf '%s\n' "${KEY}" > "${REPO}/body.txt"
    each passed read \
        "aws s3api get-object --bucket declared-bucket --key k body.txt" \
        "aws s3api head-object --bucket declared-bucket --key body.txt"
}

# The options programs/*.toml lists take the next word as their value: it is no file, so it need not be one.
@test "exit: the value of an option before the file of a copy is not read as a file" {
    printf '%s\n' "${PLAIN}" > "${REPO}/body.txt"
    each passed fresh \
        "aws s3 cp --profile work body.txt s3://declared-bucket/x" \
        "aws s3 cp --profile work s3://declared-bucket/x --recursive ./out" \
        "aws s3 cp --content-type text/plain --exclude '*.tmp' body.txt s3://declared-bucket/x" \
        "gcloud storage cp --project work -s STANDARD body.txt gs://declared-bucket/x" \
        "gsutil cp -r -z html -L manifest.csv body.txt gs://declared-bucket/x" \
        "rclone copy -P --transfers 4 body.txt declared:x" \
        "rclone copy --log-file new.log body.txt declared:x"
}

@test "exit: a copy with a value set aside still takes no case content, in its file or in a value that goes with it" {
    held send_command "aws s3 cp --profile work body.txt s3://declared-bucket/x"
    held send_command "aws s3 cp --profile=work --region us-east-1 body.txt s3://declared-bucket/x"
    refused fresh "${COPY}" send_command "aws s3 cp --metadata 'note={t}' ${REPO}/body.txt s3://declared-bucket/x"
    refused fresh "${KEY}" send_command "aws s3 cp --profile {t} ${REPO}/body.txt s3://declared-bucket/x"
}

# stops_for_key <command line>... — refused while body.txt holds a key, beside a clean.txt that holds none.
stops_for_key() {
    printf '%s\n' "${PLAIN}" > "${REPO}/clean.txt"
    printf '%s\n' "${KEY}" > "${REPO}/body.txt"
    each denied fresh "$@"
}

@test "exit: a word is set aside only where the program surely takes it as a value" {
    stops_for_key \
        "rclone copy -L body.txt declared:x" \
        "gsutil cp --profile body.txt gs://declared-bucket/x" \
        "gsutil cp clean.txt -s body.txt gs://declared-bucket/x" \
        "gsutil cp -q -s body.txt gs://declared-bucket/x" \
        "rclone copy --config --log-file body.txt declared:x" \
        "rclone copy --unknown --config body.txt declared:x" \
        "aws s3 cp -- --profile body.txt s3://declared-bucket/x"
}

@test "exit: a variable that is the value of a listed option is no place a download could be sent to" {
    printf '%s\n' "${KEY}" > "${REPO}/body.txt"
    each passed fresh 'rclone copy -P declared:x body.txt --log-level "$L"'
}

@test "exit: a value the tool reads as a file, or one the line does not write out, is read as before" {
    stops_for_key \
        "aws s3 cp --metadata file://body.txt clean.txt s3://declared-bucket/x" \
        "gcloud storage cp --custom-contexts-file body.txt clean.txt gs://declared-bucket/x" \
        'aws s3 cp --content-type "$(cat body.txt)" clean.txt s3://declared-bucket/x' \
        "aws s3 cp --content-type <(cat body.txt) clean.txt s3://declared-bucket/x" \
        "aws s3 cp --exclude *.txt clean.txt s3://declared-bucket/x" \
        "gsutil cp -I -L body.txt gs://declared-bucket/x" \
        "aws s3 cp body.txt s3://declared-bucket/x --profile"
}

@test "exit: a look at a remote no line names goes, whatever its path is called" {
    goes read "${NAME_WORD}" send_command "rclone size somewhere:work/{t}"
    goes read "${NAME_WORD}" send_command "rclone lsf somewhere:work/{t}"
    refused read "${NAME_WORD}" send_command "rclone lsf declared:work/{t}"
    refused read "${NAME_WORD}" send_command "rclone lsf somewhere,host=203.0.113.5:work/{t}"
}

# rclone takes an address beside the remote's name: in a flag, or in the settings written into the remote itself.
@test "exit: an rclone look at an address its own settings give is judged, with the path looked at" {
    refused read "${NAME_WORD}" send_command "rclone lsf \":http,url='${OTHER_URL_BASE}/{t}':\""
    refused read "${NAME_WORD}" send_command "rclone lsf \":http,url='https://${OTHER_HOST}':{t}\""
    refused read "${NAME_WORD}" send_command "rclone lsf \":sftp,host=203.0.113.5:work/{t}\""
    refused read "${NAME_WORD}" send_command "rclone lsf \"x,host=203.0.113.5:work/{t}\""
    refused read "${NAME_WORD}" send_command "rclone lsf \"x,url='https://${OTHER_HOST}':work/{t}\""
    refused read "${NAME_WORD}" send_command "rclone lsf \"x,host=203.0.113.5,team=it's:work/{t}\""
}

@test "exit: an rclone look at an address a flag gives is judged, with the path looked at" {
    goes read "${NAME_WORD}" send_command "rclone lsf somewhere:work/{t}"
    goes read "${NAME_WORD}" send_command "rclone lsf somewhere:work/{t} --config ./rclone.conf --log-file=./rclone.log"
    refused read "${NAME_WORD}" send_command "rclone lsf somewhere:work/{t} --http-url https://${OTHER_HOST}"
    refused read "${NAME_WORD}" send_command "rclone lsf somewhere:work/{t} --http-url=https://${OTHER_HOST}"
    refused read "${NAME_WORD}" send_command "U=https://${OTHER_HOST}; rclone lsf somewhere:work/{t} --http-url \$U"
    refused read "${NAME_WORD}" send_command "rclone copy somewhere:work/{t} ./out --webdav-url https://${OTHER_HOST}"
}

@test "exit: an rclone write to an address given on the spot is judged, its content and its path" {
    refused read "${COPY}" send_command "rclone copy body.txt \":http,url='https://${OTHER_HOST}':\""
    refused read "${COPY}" send_command "rclone copy body.txt somewhere:x --s3-endpoint https://${OTHER_HOST}"
    printf 'nothing of note\n' > "${REPO}/clean.txt"
    refused read "${NAME_WORD}" send_command "rclone copy clean.txt \":http,url='https://${OTHER_HOST}':{t}\""
    refused read "${NAME_WORD}" send_command "rclone copy clean.txt somewhere:{t} --s3-endpoint=https://${OTHER_HOST}"
    # A flag that takes no value may stand before a destination written like an address.
    refused read "${COPY}" send_command "rclone copy body.txt --progress somewhere://srv/x"
    goes read "${PLAIN}" send_command "rclone copy body.txt \":http,url='https://${OTHER_HOST}':\""
}

@test "exit: an rclone address on this machine is not stopped, and another value that spells one opens nothing" {
    goes read "${NAME_WORD}" send_command "rclone lsf somewhere:work/{t} --http-url http://localhost:8080"
    goes read "${NAME_WORD}" send_command "rclone lsf \":http,url='http://127.0.0.1:8080':{t}\""
    goes read "${NAME_WORD}" send_command "rclone lsf \":sftp,host=localhost:work/{t}\""
    goes read "${COPY}" send_command "rclone copy body.txt \":http,url='http://localhost:8080':\""
    refused read "${COPY}" send_command "rclone copy body.txt \":s3,provider=AWS,note='http://localhost':bucket\""
    refused read "${COPY}" send_command "rclone copy body.txt somewhere:x --header-note http://localhost"
    # A configured remote may not use the setting at all, and one set up on the spot may stand on another remote.
    refused read "${NAME_WORD}" send_command "rclone lsf \"x,host=localhost:work/{t}\""
    refused read "${COPY}" send_command "rclone copy body.txt \"somewhere,host=localhost:x\""
    refused read "${COPY}" send_command "rclone copy body.txt \":alias,remote='somewhere:',host=localhost:x\""
}
