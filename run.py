#!/bin/python
# -*- coding: utf-8 -*-
# Azure Service Tags IP update automation for F5 BIG-IP
# Version: 1.0
#-----------------------------------------------------------------------

import httplib
from urlparse import urlparse
import os
import re
import json
import commands
import datetime
import sys

#-----------------------------------------------------------------------
# User Options - Configure as desired
#-----------------------------------------------------------------------

# Azure Service Tags to collect IPv4 addresses from (matches "name"/"id" in JSON)
service_tags = [
    "LogicApps.WestEurope",
    "PowerPlatformPlex.WestEurope",
    "PowerPlatformInfra.WestEurope",
]

# Microsoft download page - JSON link is scraped from here weekly
url_ms_download_page = "https://www.microsoft.com/en-us/download/details.aspx?id=56519"

# IPs to exclude (exact match, e.g. ["13.69.109.132/30"])
noimport_ips = []

# Additional IPs to add beyond what the JSON provides
additional_ipv4 = []

# Force update even if version is unchanged (for testing)
force_record_refresh = 0                # 0=do not update, 1=update

# BIG-IP HA Configuration
device_group_name = "device-group1"
ha_config = 1                           # 0=stand alone, 1=HA paired
ha_sync = 0                           # 0=no sync, 1=sync

# Log configuration
log_level = 1                           # 0=none, 1=normal, 2=verbose

#-----------------------------------------------------------------------
# System Options - Modify only when necessary
#-----------------------------------------------------------------------

# BIG-IP Data Group name
ipv4_dg = "script-powerautomate-servicetags_ipv4_dg"

# Working directory and state files
work_directory = "/config/scripts/get-azure-servicetags/"
file_azure_version = "/config/scripts/get-azure-servicetags/g-azure_version.txt"
log_dest_file = "/config/scripts/get-azure-servicetags/g-azure_update"

#-----------------------------------------------------------------------
# Implementation - Please do not modify
#-----------------------------------------------------------------------

def log(lev, msg):
    if log_level >= lev:
        log_string = "{0:%Y-%m-%d %H:%M:%S}".format(datetime.datetime.now()) + " " + msg + "\n"
        f = open(log_dest_file, "a")
        f.write(log_string)
        f.flush()
        f.close()

def fetch_url(host, path):
    """Fetch a URL over HTTPS and return raw response body, or None on failure."""
    conn = httplib.HTTPSConnection(host)
    conn.request("GET", path)
    res = conn.getresponse()
    if res.status != 200:
        log(1, "HTTP request failed (status {0}) for: https://{1}{2}".format(res.status, host, path))
        return None
    return res.read()

def main():
    # -----------------------------------------------------------------------
    # Setup working directory
    # -----------------------------------------------------------------------
    if not os.path.exists(work_directory):
        os.makedirs(work_directory)

    # -----------------------------------------------------------------------
    # Check if this BIG-IP is ACTIVE
    # -----------------------------------------------------------------------
    result = commands.getoutput("tmsh show /cm failover-status field-fmt")

    if ("status ACTIVE" in result) or (ha_config == 0):
        log(1, "This BIG-IP is standalone or HA ACTIVE. Initiating Azure Service Tags update.")
    else:
        log(1, "This BIG-IP is HA STANDBY. Aborting.")
        sys.exit(0)

    # -----------------------------------------------------------------------
    # Scrape Microsoft download page to get the current JSON download link
    # The link starts with "https://download.microsoft.com/download" and ends with ".json"
    # -----------------------------------------------------------------------
    parsed = urlparse(url_ms_download_page)
    page_body = fetch_url(parsed.netloc, parsed.path + ("?" + parsed.query if parsed.query else ""))

    if page_body is None:
        log(1, "Failed to fetch Microsoft download page. Aborting.")
        sys.exit(0)

    links = re.findall(r'(https://download\.microsoft\.com/download[^\s"\'<>]+\.json)', page_body)

    if not links:
        log(1, "Could not find JSON download link on Microsoft download page. Aborting.")
        sys.exit(0)

    json_url = links[0]
    log(2, "Found JSON download URL: " + json_url)

    # -----------------------------------------------------------------------
    # Version check - extract date stamp from filename (e.g. ServiceTags_Public_20260608.json)
    # -----------------------------------------------------------------------
    match = re.search(r'ServiceTags_Public_(\d+)\.json', json_url)
    azure_version_latest = match.group(1) if match else "0"

    azure_version_previous = "0"
    if os.path.isfile(file_azure_version):
        f = open(file_azure_version, "r")
        azure_version_previous = f.readline().strip()
        f.close()
        log(2, "Previous version: " + azure_version_previous)
    else:
        log(1, "No previous version found. Will perform initial update.")

    log(2, "Latest version: " + azure_version_latest)

    if azure_version_latest == azure_version_previous and force_record_refresh == 0:
        log(1, "Azure Service Tags already up to date (version: " + azure_version_latest + "). Aborting.")
        sys.exit(0)

    # -----------------------------------------------------------------------
    # Download the JSON file
    # -----------------------------------------------------------------------
    parsed_json = urlparse(json_url)
    raw_data = fetch_url(parsed_json.netloc, parsed_json.path)

    if raw_data is None:
        log(1, "Failed to download Azure Service Tags JSON. Aborting.")
        sys.exit(0)

    log(2, "Successfully downloaded Azure Service Tags JSON.")
    azure_data = json.loads(raw_data)

    # -----------------------------------------------------------------------
    # Parse - collect IPv4 from all configured service_tags
    # JSON structure: values[].name matched against service_tags
    #                 values[].properties.addressPrefixes[] contains CIDRs
    # -----------------------------------------------------------------------
    list_ipv4 = []

    for entry in azure_data.get("values", []):
        if entry.get("name") not in service_tags:
            continue
        for ip in entry.get("properties", {}).get("addressPrefixes", []):
            if ":" not in ip:               # skip IPv6
                list_ipv4.append(ip)
        log(2, "Collected IPs from tag: " + entry.get("name"))

    ipv4_undup = list(set(list_ipv4 + additional_ipv4))
    for x_ip in noimport_ips:
        ipv4_undup = [x for x in ipv4_undup if x != x_ip]

    log(1, "IPv4 host/net count: " + str(len(ipv4_undup)))

    # -----------------------------------------------------------------------
    # Format for TMSH and push to data group
    # -----------------------------------------------------------------------
    ipv4_exclude_list = ""
    for ip4 in sorted(ipv4_undup):
        ipv4_exclude_list += ip4 + " { } "

    commands.getoutput("tmsh create ltm data-group internal " + ipv4_dg + " type ip")
    commands.getoutput("tmsh modify /ltm data-group internal " + ipv4_dg + " records replace-all-with { " + ipv4_exclude_list + " }")
    log(2, "Updated data group " + ipv4_dg + ".")

    # -----------------------------------------------------------------------
    # Store new version
    # -----------------------------------------------------------------------
    f = open(file_azure_version, "w")
    f.write(azure_version_latest)
    f.flush()
    f.close()
    log(2, "Stored new version: " + azure_version_latest)

    # -----------------------------------------------------------------------
    # Save config
    # -----------------------------------------------------------------------
    log(1, "Saving BIG-IP Configuration.")
    commands.getoutput("tmsh save /sys config")

    # -----------------------------------------------------------------------
    # Config Sync to HA peer
    # -----------------------------------------------------------------------
    if (ha_config == 1) and (ha_sync == 1):
        log(1, "Initiating Config-Sync.")
        commands.getoutput("tmsh run cm config-sync to-group " + device_group_name)

    log(1, "Completed Azure Service Tags IP update process.")

if __name__ == '__main__':
    main()