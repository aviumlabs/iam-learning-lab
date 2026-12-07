#!/usr/bin/env bash
#
# Migrate PersistentVolumes created by the tck8s-iam chart from the default
# `Delete` reclaim policy to `Retain`, so their data is preserved across PVC
# deletions (helm uninstall, rollout, namespace recreation, etc.).
#
# This is SAFE: setting reclaimPolicy=Retain only PREVENTS deletion of the PV
# and its data. It never deletes anything.
#
# Usage:
#   ./scripts/migrate_pv_reclaim_policy.sh [release-name] [namespace]
#
# Why run this?
#   - Existing PersistentVolumes do NOT inherit a StorageClass's reclaimPolicy.
#     A StorageClass with reclaimPolicy=Retain only affects PVs created AFTER it
#     exists. So to upgrade an EXISTING install without losing data, deploy the
#     Retain StorageClass first (helm install/upgrade), THEN run this script to
#     flip the already-bound PVs.
#   - For a clean end-to-end demo, a fresh `helm install` is sufficient: the chart
#     owns the Retain StorageClass and creates Retain PVs from scratch.
#
# Notes:
#   - The chart's PV names are cluster-generated (e.g. pvc-XXXXXX). They are
#     identified here by the PVC name they are bound to (spec.claimRef.name),
#     which carries the release fullname prefix.
#   - Verify:
#       kubectl get pv -n <namespace> -o custom-columns='NAME:.metadata.name,RECLAIM:.spec.persistentVolumeReclaimPolicy,STATUS:.status.phase'
#
# Verify:
#   kubectl get pv -n <namespace>

set -euo pipefail

RELEASE_NAME="${1:-tck8s-iam}"
NAMESPACE="${2:-tck8s-iam}"

# Derive the fullname the same way the chart's _helpers.tpl does:
#   Chart.Name truncated to 63 chars (no "-suffix").
FULLNAME="${RELEASE_NAME}"
if [ ${#FULLNAME} -gt 63 ]; then
  FULLNAME="${FULLNAME:0:63}"
fi

echo "Migrating PersistentVolumes (reclaimPolicy -> Retain) for release '${RELEASE_NAME}'"
echo "Namespace: ${NAMESPACE}   Prefix (claimRef.name): ${FULLNAME}-"
echo

# Iterate over PVs bound to a PVC whose name starts with the fullname prefix.
while IFS= read -r pv; do
  [ -z "${pv}" ] && continue
  claim="$(kubectl get pv "${pv}" -n "${NAMESPACE}" -o jsonpath='{.spec.claimRef.name}')"
  case "${claim}" in
    "${FULLNAME}-"*)
      status="$(kubectl get pv "${pv}" -n "${NAMESPACE}" -o jsonpath='{.status.phase}')"
      if [ "${status}" = "Bound" ]; then
        if kubectl patch pv "${pv}" -p '{"spec":{"persistentVolumeReclaimPolicy":"Retain"}}' -n "${NAMESPACE}"; then
          echo "  PATCHED ${pv} -> Retain"
        else
          echo "  ERROR  failed to patch ${pv}" >&2
        fi
      else
        echo "  SKIP  ${pv} (phase: ${status})"
      fi
      ;;
    *)
      echo "  SKIP  ${pv} (claim: ${claim})"
      ;;
  esac
done < <(
  kubectl get pv -n "${NAMESPACE}" \
    -o jsonpath='{range .items[*]}{.metadata.name}{"\n"}{end}'
)

echo
echo "Done. Verify with: kubectl get pv -n ${NAMESPACE} -o custom-columns='NAME:.metadata.name,RECLAIM:.spec.persistentVolumeReclaimPolicy,STATUS:.status.phase'"
