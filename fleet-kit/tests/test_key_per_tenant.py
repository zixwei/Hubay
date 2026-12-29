from app import secret_vault as sv
def test_cross_tenant_decrypt_fails():
    root=b"r"*32; a=sv._tenant_key(root,"A"); b=sv._tenant_key(root,"B")
    n,c,k=sv._encrypt(a,"A","s","v"); row={"nonce":n,"ciphertext":c}
    assert sv._decrypt([a],"A","s",row)=="v"
    try:
        sv._decrypt([b],"A","s",row); assert False
    except sv.VaultError: pass
def test_old_kid_zero():
    root=b"r"*32; a=sv._tenant_key(root,"A")
    assert sv.key_id(a)!=sv.key_id(root)
