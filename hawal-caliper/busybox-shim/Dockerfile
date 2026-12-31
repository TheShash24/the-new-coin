# Stand-in for busybox:latest.
#
# test-network/network.sh (lines 467-474) runs
#   docker run --rm -v "$(pwd):/data" busybox sh -c 'rm -rf ...'
# to delete CA material that the fabric-ca containers created as root.
#
# Docker Hub is geo-blocked from this location (CloudFront 403), so
# busybox:latest cannot be pulled. hyperledger/fabric-baseos is already cached
# locally and has sh + coreutils rm, but its default user is uid 500
# (chaincode), which cannot delete root-owned files -- real busybox defaults to
# root. This image is that base with the default user set back to root.
#
# Built offline: FROM resolves to the local image, nothing is fetched.
# Remove with: docker rmi busybox:latest
FROM hyperledger/fabric-baseos:2.5
USER root
