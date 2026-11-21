# Surveille le serveur : le crée s il n existe pas (relance tant que Paris est plein), le redémarre s il est arrêté.
# Demande un serveur ARM gratuit (Always Free) à Oracle, en boucle, jusqu'à ce qu'une place se libère.
# Les identifiants viennent des secrets GitHub (variables d'environnement), rien n'est stocké ici.
import os, time, datetime, oci

cfg = {"user": os.environ["OCI_USER"], "fingerprint": os.environ["OCI_FINGERPRINT"],
       "tenancy": os.environ["OCI_TENANCY"], "region": os.environ["OCI_REGION"],
       "key_content": os.environ["OCI_KEY"]}
t = cfg["tenancy"]
cc = oci.core.ComputeClient(cfg); vn = oci.core.VirtualNetworkClient(cfg)
ad = oci.identity.IdentityClient(cfg).list_availability_domains(t).data[0].name
DUREE_MAX = 5.6 * 3600  # un job GitHub dure 6 h au plus
debut = time.time()

def log(m): print(f"{datetime.datetime.utcnow():%d/%m %H:%M:%S} {m}", flush=True)

def existant():
    l = [i for i in cc.list_instances(t, display_name="usine").data if i.lifecycle_state not in ("TERMINATED", "TERMINATING")]
    return l[0] if l else None

def fini(inst):
    # Serveur arrêté (par Oracle ou par erreur) : on le redémarre
    if inst.lifecycle_state in ("STOPPED", "STOPPING"):
        log("serveur arrêté -> redémarrage")
        if inst.lifecycle_state == "STOPPING":
            inst = oci.wait_until(cc, cc.get_instance(inst.id), "lifecycle_state", "STOPPED", max_wait_seconds=900).data
        cc.instance_action(inst.id, "START")
    inst = oci.wait_until(cc, cc.get_instance(inst.id), "lifecycle_state", "RUNNING", max_wait_seconds=1200).data
    ip = vn.get_vnic(cc.list_vnic_attachments(t, instance_id=inst.id).data[0].vnic_id).data.public_ip
    log(f"SERVEUR EN MARCHE, IP {ip}")
    open(os.environ.get("GITHUB_OUTPUT", "/dev/null"), "a").write(f"ip={ip}\n")
    raise SystemExit(0)

if (i := existant()): fini(i)
vcn = [v for v in vn.list_vcns(t).data if v.display_name == "usine-vcn"][0]
sub = vn.list_subnets(t, vcn_id=vcn.id).data[0]
img = cc.list_images(t, operating_system="Canonical Ubuntu", operating_system_version="24.04",
                     shape="VM.Standard.A1.Flex", sort_by="TIMECREATED").data[0]
details = oci.core.models.LaunchInstanceDetails(
    compartment_id=t, availability_domain=ad, display_name="usine", shape="VM.Standard.A1.Flex",
    shape_config=oci.core.models.LaunchInstanceShapeConfigDetails(ocpus=2, memory_in_gbs=12),
    source_details=oci.core.models.InstanceSourceViaImageDetails(image_id=img.id, boot_volume_size_in_gbs=150),
    create_vnic_details=oci.core.models.CreateVnicDetails(subnet_id=sub.id, assign_public_ip=True),
    metadata={"ssh_authorized_keys": os.environ["SSH_PUB"]})

essai = 0
while time.time() - debut < DUREE_MAX:
    essai += 1
    try:
        inst = cc.launch_instance(details).data
        log(f"essai {essai} : lancé !"); fini(inst)
    except oci.exceptions.ServiceError as e:
        log(f"essai {essai} : {e.status} {e.message[:60]}")
        if e.status == 429: time.sleep(300)
        elif e.status == 500 or "capacity" in e.message.lower(): time.sleep(90)
        else: raise
log("pas de place pendant ce créneau, la prochaine exécution reprend")
