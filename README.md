Based on https://github.com/nvansluis/f5.azure_service_tag_datagroup_update


Exctracts the JSON file from this download page:
url_ms_download_page = "https://www.microsoft.com/en-us/download/details.aspx?id=56519"

Extract the relevant Service tags from JSON:
service_tags = [
    "LogicApps.WestEurope",
    "PowerPlatformPlex.WestEurope",
    "PowerPlatformInfra.WestEurope",
]

Import IPv4 into DG:
ipv4_dg = "script-powerautomate-servicetags_ipv4_dg"

--------------------------------------------------------------

Scheduled iCall config

sys icall handler periodic powerautomate_365_ip_update_handler {
    interval 3600
    script sharepoint_365_ip_update_script
}
sys icall script powerautomate_365_ip_update_script {
    app-service none
    definition {
        catch { exec python /config/scripts/get-powerautomate-ips/run.py }
    }
    description none
    events none
}
