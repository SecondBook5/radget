# Shell settings of one cluster for the Slurm wrappers. Copy it to local/site.sh in the cluster's checkout;
# config.sh sources it first. Each line gives a default, so a value set for one run still wins.

# The conda env that slurm/setup_env.sh builds, on storage with room for it.
: "${IDC_ENV:=/path/to/envs/radget}"

# The site file, when it is not local/site.toml.
# : "${RADGET_SITE:=/path/to/site.toml}"
