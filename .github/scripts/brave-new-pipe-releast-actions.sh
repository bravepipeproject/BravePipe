#!/usr/bin/env bash
# this script updates the json file with new version that BravePipe is fetching regulary

set -e

if [[ $# -lt 2 ]]; then
  echo "This needs a release tag and a apk file:"
  echo "e.g. $0 v0.22.0-1.0.5 /path/to/BravePipe_v0.22.0-1.0.5.apk"
  exit 1
fi

TAG=$1
APK_FILE=$2
CHANGE_LOG_FILE=$3 # optional
LEGACY_VERSION_NAME="${4:-${TAG##*-}-legacy}" # optional

BNP_R_MGR_REPO="bnp-r-mgr"

GITHUB_USER="bravepipeproject"
RELEASE_REPO="BravePipe"
RELEASE_BODY="Apk available at ${GITHUB_USER}/${RELEASE_REPO}@${TAG}](https://github.com/${GITHUB_USER}/${RELEASE_REPO}/releases/tag/${TAG})."

PRERELEASE="false"
if [[ "$TAG" == "latest" ]]; then
  PRERELEASE="true"
fi

# Only the real bravepipeproject/BravePipe repo may push to bnp-r-mgr.
# Any other repository (e.g. testwiese) runs in dry-run mode: api/data.json
# is generated and printed to stdout for inspection, but nothing is pushed.
DRY_RUN=false
if [[ "$GITHUB_REPOSITORY" != "${GITHUB_USER}/${RELEASE_REPO}" ]]; then
  DRY_RUN=true
  echo "Dry run: ${GITHUB_REPOSITORY} is not ${GITHUB_USER}/${RELEASE_REPO}; generating api/data.json for inspection only, nothing will be pushed."
fi

if [[ "$DRY_RUN" != "true" && -z "$GITHUB_SUPER_TOKEN" ]]; then
  echo "This script needs a GitHub personal access token."
  exit 1
fi

create_tagged_release() {
  local L_REPO=$1
  local L_BRANCH=$2
  local L_COMMIT_MSG=$3
  pushd /tmp/${L_REPO}/

  # Set the local git identity
  git config user.email "${GITHUB_USER}@users.noreply.github.com"
  git config user.name "$GITHUB_USER"

  # Obtain the release ID for the previous release of $TAG (if present)
  local previous_release_id=$(curl --user ${GITHUB_USER}:${GITHUB_SUPER_TOKEN} --request GET --silent https://api.github.com/repos/${GITHUB_USER}/${L_REPO}/releases/tags/${TAG} | jq '.id')

  # Delete the previous release (if present)
  if [[ -n "$previous_release_id" ]]; then
    echo "Deleting previous release: ${previous_release_id}"
    curl \
      --user ${GITHUB_USER}:${GITHUB_SUPER_TOKEN} \
      --request DELETE \
      --silent \
      https://api.github.com/repos/${GITHUB_USER}/${L_REPO}/releases/${previous_release_id}
  fi

  # Delete previous identical tags, if present
  git tag -d $TAG || true
  git push origin :$TAG || true

  # Add all the changed files and push the changes upstream
  git add -f .
  git commit -m "${L_COMMIT_MSG}" || true
  git push -f origin ${L_BRANCH}:${L_BRANCH}
  git tag $TAG
  git push origin $TAG

# evermind -- we don't want any release entries there  # Generate a skeleton release on GitHub
# evermind -- we don't want any release entries there  curl \
# evermind -- we don't want any release entries there    --user ${GITHUB_USER}:${GITHUB_SUPER_TOKEN} \
# evermind -- we don't want any release entries there    --request POST \
# evermind -- we don't want any release entries there    --silent \
# evermind -- we don't want any release entries there    --data @- \
# evermind -- we don't want any release entries there    https://api.github.com/repos/${GITHUB_USER}/${L_REPO}/releases <<END
# evermind -- we don't want any release entries there  {
# evermind -- we don't want any release entries there    "tag_name": "$TAG",
# evermind -- we don't want any release entries there    "name": "Auto-generated release for tag $TAG",
# evermind -- we don't want any release entries there    "body": "$RELEASE_BODY",
# evermind -- we don't want any release entries there    "draft": false,
# evermind -- we don't want any release entries there    "prerelease": $PRERELEASE
# evermind -- we don't want any release entries there  }
# evermind -- we don't want any release entries thereEND
  popd
}

addAlternative() {
        local L_ALTERNATIVE_FLAVOR="$1"
        local L_URL_ALTERNATIVE="$2"
        local L_VERSION_ALTERNATIVE="$3"
        if [ "a${L_URL_ALTERNATIVE}b" != "ab" ] ; then
            if [ "a${L_VERSION_ALTERNATIVE}b" != "ab" ] ; then
                jq \
                    --arg flavor "${L_ALTERNATIVE_FLAVOR}" \
                    --arg url "${L_URL_ALTERNATIVE}" \
                    --arg version "${L_VERSION_ALTERNATIVE}" \
                    '.flavors.github.stable.alternative_apks += [{
                        "alternative": $flavor,
                        "url": $url,
                        "version": $version
                    }]'
            else
                jq \
                    --arg flavor "${L_ALTERNATIVE_FLAVOR}" \
                    --arg url "${L_URL_ALTERNATIVE}" \
                    '.flavors.github.stable.alternative_apks += [{
                        "alternative": $flavor,
                        "url": $url
                    }]'
            fi
        else
            jq
        fi
}

addChangelog() {
        if [ "a${CHANGE_LOG_FILE}b" != "ab" ] ; then
            local L_CHANGELOG_ESCAPED="`jq -R -s  < "${CHANGE_LOG_FILE}"`"
            jq ".flavors.github.stable.change_log = ${L_CHANGELOG_ESCAPED}"
        else
            jq
        fi
}

updateJsonFile() {
    local L_URL_STABLE="$1"
    local L_URL_ALTERNATIVE="$2"
    local L_URL_ALTERNATIVE_LEGACY="$3"
    cat $JSON_FILE \
        | jq '.flavors.github.stable.version_code = '${VERSION_CODE}'' \
        | jq '.flavors.github.stable.version = "'${VERSION_NAME}'"' \
        | jq '.flavors.github.stable.apk = "'${L_URL_STABLE}'"' \
        | jq '.flavors.github.stable.alternative_apks = []' \
        | addAlternative "braveConscrypt" "${L_URL_ALTERNATIVE}" "" \
        | addAlternative "braveLegacy" "${L_URL_ALTERNATIVE_LEGACY}" "${LEGACY_VERSION_NAME}" \
        | addChangelog
}

create_json_file_and_create_tagged_release() {
    local L_BRANCH="$1"
    local L_URL_STABLE="$2"
    local L_URL_ALTERNATIVE="$3"
    local L_URL_ALTERNATIVE_LEGACY="$4"
    # checkout json release file repo
    rm -rf "/tmp/${BNP_R_MGR_REPO}"
    if [[ "$DRY_RUN" == "true" ]]; then
        git clone --branch "${L_BRANCH}" "https://github.com/${GITHUB_USER}/${BNP_R_MGR_REPO}.git" /tmp/${BNP_R_MGR_REPO}
    else
        git clone --branch "${L_BRANCH}" "https://${GITHUB_USER}:${GITHUB_SUPER_TOKEN}@github.com/${GITHUB_USER}/${BNP_R_MGR_REPO}.git" /tmp/${BNP_R_MGR_REPO}
    fi
    # update version{code,name} and download url
    updateJsonFile "$L_URL_STABLE" "$L_URL_ALTERNATIVE" "$L_URL_ALTERNATIVE_LEGACY" > "$TEMPFILE"
    mv $TEMPFILE $JSON_FILE

    echo "---- generated api/data.json ----"
    cat "$JSON_FILE"
    echo "---- end api/data.json ----"

    if [[ "$DRY_RUN" == "true" ]]; then
        echo "Dry run: skipping commit/push/tag in ${BNP_R_MGR_REPO}."
        return 0
    fi

    create_tagged_release "$BNP_R_MGR_REPO" "$L_BRANCH" "\"version\": \"$VERSION_NAME\""
}

detect_build_tools_version() {
    ls /usr/local/lib/android/sdk/build-tools/ | tail -n 1
}

BUILD_TOOLS_VERSION="${BUILD_TOOLS_VERSION:-$(detect_build_tools_version)}"

AAPT=$ANDROID_HOME/build-tools/$BUILD_TOOLS_VERSION/aapt

URL_PREFIX="https://github.com/${GITHUB_USER}/${RELEASE_REPO}/releases/download/${TAG}"
URL="$URL_PREFIX/BravePipe_${TAG}.apk"
URL_CONSCRYPT="$URL_PREFIX/BravePipe_conscrypt_${TAG}.apk"
URL_LEGACY="$URL_PREFIX/BravePipe_legacy_v${LEGACY_VERSION_NAME}.apk"
VERSION_NAME=${TAG#v}
VERSION_CODE="$($AAPT d badging $APK_FILE | grep -Po "(?<=\sversionCode=')([0-9.-]+)")"

TEMPFILE="$(mktemp  -p /tmp -t sdflhXXXXXXXXX)"
JSON_FILE=/tmp/${BNP_R_MGR_REPO}/api/data.json

create_json_file_and_create_tagged_release "master" "$URL" "$URL_CONSCRYPT" "$URL_LEGACY"
