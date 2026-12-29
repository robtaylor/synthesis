// Nested choices and rotations, with some that only look like rotations.
module selects (
    input logic [15:0] op, a, b,
    input logic [2:0] kind,
    input logic [3:0] by,
    input logic [4:0] far,
    output logic [15:0] nested, chain, twice,
    output logic [7:0] table_out,
    output logic [15:0] left, right, wrapped, near_miss,
    output logic [11:0] twelve, twelve_far,
    output logic [15:0] plain_left, plain_right
);
    always_comb begin
        nested = op;
        case (op[1:0])
            2'd0: case (op[15:13])
                3'd0: nested = {4'd0, a[11:0]};
                3'd2, 3'd6: nested = op[14] ? {op[13], b[14:0]} : a;
                3'd3: if (op[13]) nested = b;
                3'd5: nested = {op[15:13], op[1:0], 11'd5};
                default: ;
            endcase
            2'd1: if (kind == 3'd4) nested = a; else if (kind[2]) nested = b; else if (kind == 3'd5) nested = '0;
            2'd2: nested = kind == 3'd1 ? a : kind == 3'd2 ? b : kind == 3'd3 ? ~a : 16'd1;
            default: ;
        endcase
    end

    // More conditions than one level should hold, and several can be true.
    always_comb begin
        if (op[0]) chain = a;
        else if (op[3] & b[0]) chain = b;
        else if (op[5] | b[1]) chain = {a[7:0], b[7:0]};
        else if (op[7]) chain = 16'd7;
        else if (a[0] ^ b[2]) chain = op;
        else if (op[9]) chain = ~b;
        else chain = '0;
    end

    // A choice with two readers.
    logic [15:0] shared;
    assign shared = kind[0] ? a : b;
    assign twice = kind[1] ? shared : kind[2] ? shared ^ op : 16'hffff;

    always_comb begin
        case (op[7:3])
            5'd1, 5'd2, 5'd3, 5'd4: table_out = 8'h11;
            5'd9: table_out = {3'd0, op[7:3]};
            5'd20: table_out = 8'hfe;
            5'd31: table_out = a[7:0];
            default: table_out = 8'h80;
        endcase
    end

    logic [3:0] back;
    assign back = 4'd0 - by;
    assign left = (a << by) | (a >> (5'd16 - by));
    assign right = (a << (5'd16 - by)) | (a >> by);
    assign wrapped = (a << back) | (a >> by);
    // The usual way to write it, where the amount gets 32 bits.
    assign plain_left = (a << by) | (a >> (16 - by));
    assign plain_right = (a >> by) | (a << (16 - by));
    assign near_miss = (a << by) | (a >> (5'd15 - by));
    // An amount above 12 doesn't rotate.
    assign twelve = (a[11:0] << by[2:0]) | (a[11:0] >> (4'd12 - by[2:0]));
    assign twelve_far = (a[11:0] << far) | (a[11:0] >> (5'd12 - far));
endmodule
